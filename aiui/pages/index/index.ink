<script def>
{
    "navigationBarTitleText": "Speech Agent"
}
</script>

<script setup>
import config from '../../config.js';
import { demoTask, demoTurn, mockVoiceLevel } from '../../lib/demo.js';
import { createCancellation } from '../../lib/http.js';
import { scanSettings } from '../../lib/pairing.js';
import { runTurn } from '../../lib/agent.js';
import { loadSettings, read, write } from '../../lib/state.js';
import { transcriptOf } from '../../lib/voice.js';
import { taskClient } from '../../tools/index.js';

function completionMessage(item) {
    return {
        role: 'assistant',
        completion: true,
        title: 'SUBAGENT - ' + item.goal,
        citation: item.source_message?.replace(/\s+/g, ' ').trim() || '',
        content: item.output || 'Task ' + item.status + '.',
    };
}

function restoreMessage(message) {
    if (!message.completion) {
        return message;
    }
    if (message.title) {
        const citation = /^In reply to “([\s\S]*)”$/.exec(message.citation || '');
        return citation ? { ...message, citation: citation[1] } : message;
    }
    const legacy = /^Task (completed|failed|cancelled) · ([^\n]*)(?:\n([\s\S]*))?$/.exec(message.content);
    if (!legacy) {
        return { ...message, title: 'Subagent' };
    }
    const [, status, goal, body = ''] = legacy;
    const citation = /^In reply to “([\s\S]*?)”(?:\n|$)/.exec(body);
    return completionMessage({
        status, goal, source_message: citation?.[1], output: citation ? body.slice(citation[0].length) : body,
    });
}

export default {
    data: {
        demoMode: false, pairing: false,
        history: [], badges: [], extraTasks: 0, chatStatus: '', recording: false, cancellingDraft: false, draft: '', dotWidth: 8, dotHeight: 8,
    },

    onLoad() {
        this.demo = config.demo === true;
        this.demoTurns = 0;
        this.demoTasks = new Map();
        this.settings = this.demo ? {} : loadSettings();
        const saved = this.demo ? {} : read('conversation', null) || { chat: read('chat', []) };
        this.chat = (saved.chat || []).map(restoreMessage);
        this.completionIds = new Set(saved.completionIds || []);
        this.setData({ history: [...this.chat], demoMode: this.demo });
    },

    onShow() {
        this.visible = true;
        this.refreshTasks();
    },

    onHide() {
        this.visible = false;
        if (this.pollTimer != null) {
            clearTimeout(this.pollTimer);
            this.pollTimer = null;
        }
        this.poll?.abort();
        if (this.demoReply != null) {
            clearTimeout(this.demoReply);
            this.demoReply = null;
        }
        this.cancelVoice();
        this.setData({ recording: false, chatStatus: '' });
    },

    onUnload() {
        this.onHide();
        this.turn?.abort();
        for (const task of this.demoTasks.values()) {
            clearTimeout(task.timer);
        }
        this.demoTasks.clear();
    },

    onNetworkStatus(event) {
        if (event.online) {
            this.refreshTasks();
        }
    },

    saveConversation(chat, completionIds = this.completionIds) {
        write('conversation', { chat, completionIds: [...completionIds] });
        this.chat = chat;
        this.completionIds = completionIds;
    },

    async syncCompletions(client, controller) {
        const items = await client.completions();
        if (controller.aborted || !this.visible || !Array.isArray(items) || !items.length) {
            return;
        }
        const ids = new Set(this.completionIds);
        const chat = [...this.chat];
        const acknowledged = [];
        for (const item of items) {
            if (!item || typeof item.id !== 'string' || typeof item.goal !== 'string'
                || typeof item.output !== 'string' || !['completed', 'failed', 'cancelled'].includes(item.status)) {
                continue;
            }
            acknowledged.push(item.id);
            if (!ids.has(item.id)) {
                chat.push(completionMessage(item));
                ids.add(item.id);
            }
        }
        if (!acknowledged.length) {
            return;
        }
        if (ids.size !== this.completionIds.size) {
            const updated = chat;
            this.saveConversation(updated, ids);
            this.setData({ history: [...updated] });
        }
        if (!controller.aborted && this.visible) {
            await client.acknowledge(acknowledged);
        }
    },

    async refreshTasks() {
        if (this.pollTimer != null) {
            clearTimeout(this.pollTimer);
            this.pollTimer = null;
        }
        if (!this.visible || this.poll || !this.settings.taskUrl || !this.settings.taskToken) {
            return;
        }
        const controller = createCancellation();
        const timeout = setTimeout(() => controller.abort(), 8000);
        this.poll = controller;
        try {
            const client = taskClient(this.settings, controller.signal);
            const [status] = await Promise.allSettled([
                client.listActive(),
                this.syncCompletions(client, controller),
            ]);
            if (status.status === 'rejected') {
                throw status.reason;
            }
            const tasks = status.value;
            if (!Array.isArray(tasks)) {
                throw new Error('Invalid task response.');
            }
            if (this.visible && !controller.aborted) {
                const active = tasks;
                this.setData({
                    badges: active.slice(0, 2).map(task => ({
                        id: task.id, label: task.goal.length > 16 ? task.goal.slice(0, 15) + '…' : task.goal,
                        status: task.status,
                    })),
                    extraTasks: Math.max(0, active.length - 2),
                });
            }
        } catch (error) {
            if (this.visible && !controller.aborted) {
                this.setData({ badges: [], extraTasks: 0 });
            }
        } finally {
            clearTimeout(timeout);
            if (this.poll === controller) {
                this.poll = null;
                if (this.visible) {
                    this.pollTimer = setTimeout(() => this.refreshTasks(), 3000);
                }
            }
        }
    },

    async pairSettings() {
        if (this.demo || this.data.pairing || this.recognition || this.turn) {
            return;
        }
        this.setData({ pairing: true, chatStatus: 'Aim at the settings QR code' });
        try {
            await scanSettings();
            this.settings = loadSettings();
            this.poll?.abort();
            this.setData({ chatStatus: 'Settings synced' });
            this.refreshTasks();
        } catch (error) {
            this.setData({ chatStatus: error.message || 'Could not scan settings QR.' });
        } finally {
            this.setData({ pairing: false });
        }
    },

    onKeyUp(event) {
        if (event.code === 'KeyP') {
            event.preventDefault();
            this.pairSettings();
        } else if (event.code === 'Backspace' && this.data.recording) {
            event.preventDefault();
            this.cancelVoice(true);
        } else if (event.code === 'Enter') {
            event.preventDefault();
            if (this.demo) {
                this.recordDemo();
            } else {
                this.toggleVoice();
            }
        }
    },

    updateDot(level) {
        this.setData({
            dotWidth: 8 + Math.round(level * 4),
            dotHeight: 8 + Math.round(level * 12),
        });
    },

    recordDemo() {
        if (!this.demo || this.data.recording || this.data.cancellingDraft || this.demoReply != null) {
            return;
        }
        const [input, reply] = demoTurn(this.demoTurns);
        const words = input.split(' ');
        const start = Date.now();
        this.setData({ recording: true, draft: '', chatStatus: '' });
        this.demoPulse = setInterval(() => {
            const elapsed = Date.now() - start;
            this.updateDot(mockVoiceLevel(elapsed));
            const count = Math.min(words.length, 1 + Math.floor(elapsed * words.length / 4000));
            this.setData({ draft: words.slice(0, count).join(' ') });
        }, 80);
        this.demoRecording = setTimeout(() => {
            this.cancelVoice();
            this.chat.push({ role: 'user', content: input });
            this.setData({ history: [...this.chat], chatStatus: 'Thinking…' });
            this.demoReply = setTimeout(() => {
                this.demoReply = null;
                this.demoTurns += 1;
                let response = reply;
                if (this.demoTurns % 2 === 1) {
                    const id = 'demo_' + this.demoTurns;
                    const { label, output } = demoTask(this.demoTurns);
                    const timer = setTimeout(() => {
                        this.demoTasks.delete(id);
                        this.updateDemoBadges();
                        this.chat.push(completionMessage({
                            status: 'completed', goal: label, source_message: input, output,
                        }));
                        this.setData({ history: [...this.chat] });
                    }, 12000);
                    this.demoTasks.set(id, { label, timer });
                    this.updateDemoBadges();
                    response = 'I started a task for ' + label.toLowerCase() + '.';
                }
                this.chat.push({ role: 'assistant', content: response });
                this.setData({ history: [...this.chat], chatStatus: '' });
            }, 650);
        }, 4000);
    },

    updateDemoBadges() {
        const active = Array.from(this.demoTasks, ([id, task]) => ({
            id, label: task.label, status: 'running',
        })).reverse();
        this.setData({ badges: active.slice(0, 2), extraTasks: Math.max(0, active.length - 2) });
    },

    toggleVoice() {
        if (this.turn || this.data.pairing || this.data.cancellingDraft) {
            return;
        }
        if (this.recognition) {
            if (this.data.recording) {
                this.setData({ recording: false, draft: '', chatStatus: 'Finalizing transcript…' });
                this.recognition.stop();
            }
            return;
        }
        if (typeof SpeechRecognition !== 'function') {
            this.setData({ chatStatus: 'Speech recognition is unavailable on this runtime.' });
            return;
        }

        const recognition = new SpeechRecognition();
        recognition.continuous = true;
        recognition.interimResults = true;
        this.recognition = recognition;
        this.finalTranscript = '';
        this.setData({ recording: true, draft: '', chatStatus: '' });
        this.updateDot(0);
        recognition.onspeechstart = () => {
            if (this.recognition === recognition) {
                this.updateDot(0.8);
            }
        };
        recognition.onspeechend = () => {
            if (this.recognition === recognition) {
                this.updateDot(0);
            }
        };
        recognition.onresult = event => {
            if (this.recognition === recognition) {
                this.finalTranscript = transcriptOf(event.results, true);
                this.setData({ draft: transcriptOf(event.results) });
            }
        };
        recognition.onend = () => {
            if (this.recognition === recognition) {
                const text = this.finalTranscript;
                this.recognition = null;
                this.setData({ recording: false, draft: '', chatStatus: text ? '' : 'No speech recognized.' });
                if (text) {
                    this.send(text);
                }
            }
        };
        recognition.onerror = event => {
            if (this.recognition === recognition) {
                this.cancelVoice();
                this.setData({ chatStatus: event.message || 'Speech recognition failed.' });
            }
        };
        try {
            recognition.start();
        } catch (error) {
            this.cancelVoice();
            this.setData({ chatStatus: error.message || 'Could not start speech recognition.' });
        }
    },

    cancelVoice(animate = false) {
        if (this.cancelAnimationTimer != null) {
            clearTimeout(this.cancelAnimationTimer);
            this.cancelAnimationTimer = null;
        }
        if (this.demoRecording != null) {
            clearTimeout(this.demoRecording);
            this.demoRecording = null;
        }
        if (this.demoPulse != null) {
            clearInterval(this.demoPulse);
            this.demoPulse = null;
        }
        const recognition = this.recognition;
        this.recognition = null;
        this.finalTranscript = '';
        recognition?.abort();
        const reset = { recording: false, cancellingDraft: false, draft: '', dotWidth: 8, dotHeight: 8, chatStatus: '' };
        if (animate) {
            this.setData({ recording: false, cancellingDraft: true, chatStatus: 'Draft cancelled' });
            this.cancelAnimationTimer = setTimeout(() => {
                this.cancelAnimationTimer = null;
                this.setData(reset);
            }, 260);
        } else {
            this.setData(reset);
        }
    },

    async send(content) {
        if (this.turn) {
            return;
        }
        const controller = createCancellation();
        const timeout = setTimeout(() => controller.abort(), 90000);
        this.turn = controller;
        const settings = this.settings;
        const chat = [...this.chat, { role: 'user', content }];
        try {
            this.saveConversation(chat);
            this.setData({ history: [...chat], chatStatus: 'Thinking…' });
            const client = taskClient(settings, controller.signal, content);
            const reply = await runTurn(chat, settings, client, controller);
            if (!controller.aborted) {
                const updated = [...this.chat, { role: 'assistant', content: reply }];
                this.saveConversation(updated);
                this.setData({ history: [...updated], chatStatus: '' });
            }
        } catch (error) {
            if (this.turn === controller) {
                this.setData({ chatStatus: controller.aborted ? 'Turn interrupted.' : error.message });
            }
        } finally {
            clearTimeout(timeout);
            if (this.turn === controller) {
                this.turn = null;
                this.refreshTasks();
            }
        }
    },
};
</script>

<page>
    <view ink:if="{{!demoMode}}" class="pair_settings" bindtap="pairSettings">
        <text>Pair settings</text>
    </view>
    <view class="history">
        <view ink:for="{{history}}" class="message">
            <text class="speaker">{{item.title || (item.role == 'user' ? 'YOU' : 'AGENT')}}</text>
            <view ink:if="{{item.citation}}" class="citation_row">
                <text>Replying:&#160;</text>
                <text class="citation">{{item.citation}}</text>
            </view>
            <text>{{item.content}}</text>
        </view>
        <view ink:if="{{recording || cancellingDraft}}"
            class="message {{cancellingDraft ? 'draft_cancelling' : ''}}">
            <text class="speaker">YOU</text>
            <view class="draft_row">
                <view class="dot_slot">
                    <view class="record_dot" style="width: {{dotWidth}}px; height: {{dotHeight}}px;"></view>
                </view>
                <text class="draft_text">{{draft || 'Listening…'}}</text>
            </view>
        </view>
    </view>

    <view ink:if="{{badges.length}}" class="badges">
        <view ink:for="{{badges}}" ink:key="id" class="badge">
            <text>{{item.status}} · {{item.label}}</text>
        </view>
        <view ink:if="{{extraTasks}}" class="badge"><text>+{{extraTasks}}</text></view>
    </view>

    <view class="voice" bindtap="recordDemo">
        <text class="status">{{chatStatus || (recording ? 'Backspace to cancel' : 'Enter to record')}}</text>
    </view>
</page>

<style>
.history {
    width: 100%;
    box-sizing: border-box;
    padding: 46px 18px 46px;
    color: #40ff5e;
    font-size: 16px;
}

.message {
    display: flex;
    flex-direction: column;
    padding: 8px 0;
}

.speaker, .badge, .status {
    font-size: 13px;
}

.speaker {
    font-weight: 600;
}

.citation_row {
    display: flex;
    flex-direction: row;
    color: #269937;
}

.citation {
    flex: 1;
    min-width: 0;
    font-style: italic;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}

.pair_settings {
    position: fixed;
    top: 8px;
    left: 16px;
    padding: 3px 5px;
    color: #40ff5e;
    background-color: #000000;
    font-size: 13px;
}

.badges {
    position: fixed;
    top: 8px;
    right: 16px;
    display: flex;
    flex-direction: row;
    color: #40ff5e;
}

.badge {
    margin-left: 4px;
    padding: 3px 5px;
    border: 1px solid rgba(64, 255, 94, 0.48);
    border-radius: 8px;
    background-color: #000000;
}

.voice {
    position: fixed;
    bottom: 8px;
    left: 0;
    right: 0;
    display: flex;
    flex-direction: column;
    align-items: center;
    color: #40ff5e;
}

.draft_row {
    display: flex;
    flex-direction: row;
}

.draft_cancelling {
    animation: draft_dismiss 220ms ease-out forwards;
}

@keyframes draft_dismiss {
    from { opacity: 1; transform: translateX(0); }
    to { opacity: 0; transform: translateX(-12px); }
}

.dot_slot {
    display: flex;
    width: 22px;
    height: 20px;
    align-items: center;
    justify-content: center;
}

.record_dot {
    border-radius: 8px;
    background-color: #40ff5e;
}

.draft_text {
    flex: 1;
    min-width: 0;
}

.status {
    text-align: center;
}
</style>
