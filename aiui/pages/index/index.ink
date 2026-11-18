<script def>
{
    "navigationBarTitleText": "Speech Agent"
}
</script>

<script setup>
import { createCancellation } from '../../lib/http.js';
import { runTurn } from '../../lib/agent.js';
import { fields, loadSettings, read, write } from '../../lib/state.js';
import { taskClient } from '../../tools/index.js';

export default {
    data: {
        tab: 'chat', chat: [], tasks: [], settingsFields: [], draft: '',
        chatStatus: '', taskStatus: '', settingsStatus: '', listening: false, busy: false,
    },

    onLoad() {
        this.settings = loadSettings();
        this.setData({ chat: read('chat', []) });
    },

    onShow() {
        this.visible = true;
        this.refreshTasks();
    },

    onHide() {
        this.visible = false;
        clearTimeout(this.pollTimer);
        this.poll?.abort();
        this.stopRecognition();
    },

    onUnload() {
        this.onHide();
        this.turn?.abort();
    },

    async refreshTasks() {
        clearTimeout(this.pollTimer);
        if (!this.visible || this.poll || !this.settings.taskUrl || !this.settings.taskToken) {
            return;
        }
        const controller = createCancellation();
        const timeout = setTimeout(() => controller.abort(), 8000);
        this.poll = controller;
        try {
            const tasks = await taskClient(this.settings, controller.signal).list();
            if (!Array.isArray(tasks)) {
                throw new Error('Invalid task response.');
            }
            if (this.visible && !controller.aborted) {
                const seen = new Set(read('seenTasks', []));
                const finished = tasks.filter(task => ['completed', 'failed'].includes(task.status));
                const latest = finished.find(task => !seen.has(task.id));
                write('seenTasks', [...seen, ...finished.filter(task => !seen.has(task.id)).map(task => task.id)]);
                const active = task => ['queued', 'running'].includes(task.status);
                this.setData({
                    tasks: tasks.filter(active).concat(tasks.filter(task => !active(task))),
                    taskStatus: latest ? 'Task ' + latest.status + ' · ' + latest.goal
                        : this.taskNotice || '',
                });
                if (latest) {
                    this.taskNotice = 'Task ' + latest.status + ' · ' + latest.goal;
                }
            }
        } catch (error) {
            if (this.visible && this.poll === controller) {
                this.setData({ taskStatus: 'Could not refresh tasks.' });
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

    openChat() {
        this.setData({ tab: 'chat' });
    },

    openTasks() {
        this.setData({ tab: 'tasks' });
        this.refreshTasks();
    },

    openSettings() {
        this.stopRecognition();
        this.pendingSettings = { ...this.settings };
        this.setData({
            tab: 'settings', settingsStatus: '',
            settingsFields: fields.map(field => ({
                ...field,
                value: field.secret ? '' : this.settings[field.key],
                placeholder: field.secret && this.settings[field.key] ? 'Saved · enter to replace' : '',
            })),
        });
    },

    editSetting(event) {
        this.pendingSettings[event.currentTarget.dataset.key] = event.detail.value;
    },

    saveSettings() {
        const settings = Object.fromEntries(
            Object.entries(this.pendingSettings).map(([key, value]) => [key, value.trim()])
        );
        if (!settings.model || !settings.modelUrl) {
            this.setData({ settingsStatus: 'Enter the model and API URL.' });
            return;
        }
        write('settings', settings);
        this.settings = settings;
        this.poll?.abort();
        this.setData({ tasks: [], taskStatus: '', settingsFields: [] });
        this.taskNotice = '';
        this.openChat();
        this.refreshTasks();
    },

    updateDraft(event) {
        this.setData({ draft: event.detail.value });
    },

    sendDraft() {
        if (!this.data.busy && this.data.draft.trim()) {
            const text = this.data.draft.trim();
            this.setData({ draft: '' });
            this.send(text);
        }
    },

    speak() {
        if (this.data.busy) {
            return;
        }
        if (this.recognition) {
            this.recognition.stop();
            return;
        }
        if (typeof SpeechRecognition !== 'function') {
            this.setData({ chatStatus: 'Speech recognition is unavailable on this runtime.' });
            return;
        }
        const recognition = new SpeechRecognition();
        this.recognition = recognition;
        recognition.onresult = event => {
            const result = event.results[event.resultIndex ?? 0];
            const text = result?.[0]?.transcript?.trim();
            if (this.recognition === recognition && result?.isFinal !== false && text) {
                this.stopRecognition();
                this.send(text);
            }
        };
        recognition.onerror = event => {
            if (this.recognition === recognition) {
                this.stopRecognition();
                this.setData({ chatStatus: 'Speech error · ' + (event.error || 'recognition failed') });
            }
        };
        recognition.onend = () => {
            if (this.recognition === recognition) {
                this.recognition = null;
                this.setData({ listening: false, chatStatus: 'No speech recognized.' });
            }
        };
        try {
            recognition.start();
            this.setData({ listening: true, chatStatus: 'Listening…' });
        } catch (error) {
            this.stopRecognition();
            this.setData({ chatStatus: 'Could not start speech recognition.' });
        }
    },

    stopRecognition() {
        if (this.recognition) {
            const recognition = this.recognition;
            this.recognition = null;
            recognition.abort();
            this.setData({ listening: false, chatStatus: '' });
        }
    },

    async send(content) {
        if (this.turn) {
            return;
        }
        this.stopRecognition();
        const controller = createCancellation();
        const timeout = setTimeout(() => controller.abort(), 90000);
        this.turn = controller;
        const settings = this.settings;
        const chat = [...this.data.chat, { role: 'user', content }].slice(-80);
        this.setData({ chat, busy: true, chatStatus: 'Thinking…' });
        try {
            write('chat', chat);
            const reply = await runTurn(chat, settings, taskClient(settings, controller.signal), controller);
            if (!controller.aborted) {
                const updated = [...chat, { role: 'assistant', content: reply }].slice(-80);
                write('chat', updated);
                this.setData({ chat: updated, chatStatus: '' });
            }
        } catch (error) {
            if (this.turn === controller) {
                this.setData({ chatStatus: controller.aborted ? 'Turn interrupted.' : error.message });
            }
        } finally {
            clearTimeout(timeout);
            if (this.turn === controller) {
                this.turn = null;
                this.setData({ busy: false });
                this.refreshTasks();
            }
        }
    },
};
</script>

<page>
    <view class="screen">
        <view class="tabs">
            <button class="action" bindtap="openChat">Chat</button>
            <button class="action" bindtap="openTasks">Tasks</button>
            <button class="action" bindtap="openSettings">Settings</button>
        </view>

        <view wx:if="{{taskStatus}}" class="status"><text>{{taskStatus}}</text></view>
        <view wx:if="{{tab == 'chat'}}" class="panel">
            <scroll-view class="body" scroll-y="{{true}}">
                <view wx:for="{{chat}}" wx:key="index" class="entry">
                    <text class="label">{{item.role == 'user' ? 'YOU' : 'AGENT'}}</text>
                    <text>{{item.content}}</text>
                </view>
            </scroll-view>
            <text wx:if="{{chatStatus}}" class="status">{{chatStatus}}</text>
            <view class="composer">
                <input class="draft" placeholder="Message" value="{{draft}}" bindinput="updateDraft"/>
                <button class="action" bindtap="sendDraft" disabled="{{busy}}">Send</button>
                <button class="action" bindtap="speak" disabled="{{busy}}">{{listening ? 'Finish' : 'Speak'}}</button>
            </view>
        </view>

        <view wx:elif="{{tab == 'tasks'}}" class="panel">
            <scroll-view class="body" scroll-y="{{true}}">
                <text wx:if="{{!tasks.length}}">No tasks to show. Check the task server in Settings.</text>
                <view wx:for="{{tasks}}" wx:key="id" class="entry">
                    <text class="label">{{item.status}}</text>
                    <text>{{item.goal}}</text>
                    <text wx:if="{{item.output}}">{{item.output}}</text>
                </view>
            </scroll-view>
        </view>

        <view wx:else class="panel">
            <scroll-view class="body" scroll-y="{{true}}">
                <view wx:for="{{settingsFields}}" wx:key="key" class="entry">
                    <text>{{item.label}}</text>
                    <input class="field" value="{{item.value}}" placeholder="{{item.placeholder}}"
                        data-key="{{item.key}}" bindinput="editSetting"/>
                </view>
            </scroll-view>
            <text wx:if="{{settingsStatus}}" class="status">{{settingsStatus}}</text>
            <button class="action" bindtap="saveSettings">Save settings</button>
        </view>
    </view>
</page>

<style>
.screen {
    display: flex;
    flex-direction: column;
    width: 100%;
    height: 100%;
    padding: 12px 16px;
    color: #40ff5e;
    background-color: #000000;
    font-size: 16px;
}

.tabs, .composer {
    display: flex;
    flex-direction: row;
    align-items: center;
}

.panel, .body {
    flex: 1;
    min-height: 0;
}

.panel, .entry {
    display: flex;
    flex-direction: column;
}

.entry, .status {
    padding: 6px 0;
    border-bottom: 1px solid rgba(64, 255, 94, 0.24);
}

.label, .status {
    font-size: 13px;
}

.label {
    font-weight: 600;
}

.action, .field, .draft {
    color: #40ff5e;
    background-color: #000000;
    border: 1px solid rgba(64, 255, 94, 0.48);
    border-radius: 4px;
    min-height: 32px;
    padding: 4px 8px;
}

.action {
    margin-right: 6px;
}

.draft {
    flex: 1;
    margin-right: 6px;
}
</style>
