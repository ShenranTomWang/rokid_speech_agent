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
        taskId: item.id,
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

const historyWindow = 24;
const historyShift = 12;

function messageTitle(message) {
    if (message.completion && message.title) {
        const title = message.title.replace(/\s+/g, ' ').trim();
        const characters = Array.from(title);
        return characters.length > 48 ? characters.slice(0, 47).join('').trimEnd() + '…' : title;
    }
    return message.title || (message.role === 'user' ? 'YOU' : 'AGENT');
}

export default {
    data: {
        needsPairing: false, pairing: false, previewExpired: false, previewError: '', selected: -1, replyTo: null,
        history: [], badges: [], extraTasks: 0, chatStatus: '', recording: false, cancellingDraft: false, draft: '', dotWidth: 8, dotHeight: 8,
    },

    onLoad() {
        this.demo = config.demo === true;
        this.demoTurns = 0;
        this.demoTasks = new Map();
        this.settings = this.demo ? {} : loadSettings();
        const saved = this.demo ? {} : read('conversation', null) || { chat: read('chat', []) };
        this.chat = this.demo ? [
            { role: 'user', content: 'What could I do by the waterfront this weekend?' },
            { role: 'assistant', content: 'Try a walk from English Bay along the seawall.' },
        ] : (saved.chat || []).map(restoreMessage);
        this.completionIds = new Set(saved.completionIds || []);
        this.showHistory({ needsPairing: !this.demo && !this.settings.paired && !this.settings.devPreview });
    },

    onShow() {
        this.visible = true;
        this.refreshTasks();
        if (this.settings.devPreview) {
            this.readPreviewInput();
        }
    },

    onHide() {
        this.visible = false;
        this.pendingReveal = null;
        if (this.previewInputTimer != null) {
            clearTimeout(this.previewInputTimer);
        }
        this.previewInputPoll?.abort();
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
            this.showHistory();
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
        if (!this.visible || this.data.needsPairing || this.data.previewExpired
            || this.poll || !this.settings.taskUrl || !this.settings.taskToken) {
            return;
        }
        const controller = createCancellation();
        const timeout = setTimeout(() => controller.abort(), 8000);
        this.poll = controller;
        try {
            const client = taskClient(this.settings, controller.signal);
            const [status, completion] = await Promise.allSettled([
                client.listActive(),
                this.syncCompletions(client, controller),
            ]);
            if ([status, completion].some(result => result.status === 'rejected' && result.reason?.status === 401)) {
                if (this.visible && !controller.aborted) {
                    this.handleUnauthorized();
                }
                return;
            }
            if (status.status === 'rejected') {
                throw status.reason;
            }
            const tasks = status.value;
            if (!Array.isArray(tasks)) {
                throw new Error('Invalid task response.');
            }
            if (this.visible && !controller.aborted) {
                this.showTaskQuestions(tasks);
                const active = tasks;
                this.setData({
                    badges: active.slice(0, 2).map(task => ({
                        id: task.id, label: task.goal.length > 16 ? task.goal.slice(0, 15) + '…' : task.goal,
                        status: task.status === 'awaiting_input' ? 'Reply needed' : task.status,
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
                if (this.visible && !this.data.needsPairing && !this.data.previewExpired) {
                    this.pollTimer = setTimeout(() => this.refreshTasks(), 3000);
                }
            }
        }
    },

    showTaskQuestions(tasks) {
        const chat = [...this.chat];
        for (const task of tasks) {
            if (task.status !== 'awaiting_input' || typeof task.id !== 'string'
                || !Number.isInteger(task.revision) || typeof task.output !== 'string'
                || chat.some(message => message.taskQuestion?.id === task.id
                    && message.taskQuestion.revision === task.revision)) {
                continue;
            }
            chat.push({
                role: 'assistant',
                title: 'Codex · ' + task.goal,
                content: task.output,
                taskQuestion: { id: task.id, revision: task.revision },
            });
        }
        if (chat.length !== this.chat.length) {
            this.saveConversation(chat);
            this.showHistory();
        }
    },

    handleUnauthorized() {
        if (this.settings.devPreview) {
            this.poll?.abort();
            this.previewInputPoll?.abort();
            this.turn?.abort();
            this.setData({ previewExpired: true, badges: [], extraTasks: 0 });
            return;
        }
        write('paired_settings', null);
        write('paired_model_provider', null);
        this.settings = loadSettings();
        this.poll?.abort();
        this.turn?.abort();
        this.cancelVoice();
        this.setData({
            needsPairing: true, badges: [], extraTasks: 0,
            chatStatus: 'Access revoked. Scan a new code from the backend.',
        });
    },

    async pairSettings() {
        if (!this.data.needsPairing || this.data.pairing || this.recognition || this.turn) {
            return;
        }
        this.setData({ pairing: true, chatStatus: 'Aim at the settings QR code' });
        try {
            await scanSettings();
            this.settings = loadSettings();
            this.poll?.abort();
            this.setData({ needsPairing: false, chatStatus: 'Settings synced' });
            this.refreshTasks();
        } catch (error) {
            this.setData({ chatStatus: error.message || 'Could not scan settings QR.' });
        } finally {
            this.setData({ pairing: false });
        }
    },

    showHistory(patch = {}, direction = 0) {
        const selected = patch.selected ?? this.data.selected;
        const chat = this.streamedReply
            ? [...this.chat, { role: 'assistant', content: this.streamedReply, streaming: true }]
            : this.chat;
        let start = this.historyStart ?? 0;
        if (selected < 0) {
            start = Math.max(0, chat.length - historyWindow);
        } else if (selected <= start) {
            start = Math.max(0, selected - historyShift);
        } else if (selected >= start + historyWindow - 1 && start + historyWindow < chat.length) {
            start = Math.max(0, selected - historyShift);
        }
        const previousStart = this.historyStart ?? 0;
        const anchor = Math.max(previousStart, start);
        const preserveOffset = start !== previousStart && anchor < previousStart + this.data.history.length
            && anchor < start + historyWindow && (direction !== 0 || selected >= 0);
        const before = preserveOffset ? this.threadLayout() : null;
        const end = Math.min(chat.length, start + historyWindow);
        const positionChanged = start !== this.historyStart || selected !== this.data.selected;
        this.historyStart = start;
        const history = chat.slice(start, end).map((message, offset) => ({
            ...message, streaming: message.streaming === true, displayTitle: messageTitle(message), index: start + offset,
        }));
        this.setData({ ...patch, history });
        if (positionChanged || selected < 0) {
            const reveal = () => {
                if (this.pendingReveal === reveal) {
                    this.pendingReveal = null;
                    if (before) {
                        const after = this.threadLayout();
                        if (after) {
                            const top = before.offset - this.messageOffset(before.heights, anchor - previousStart)
                                + this.messageOffset(after.heights, anchor - start);
                            after.thread.scrollTo({ top, behavior: 'instant' });
                        }
                    }
                    this.revealSelection(direction, positionChanged && (direction !== 0 || selected >= 0));
                }
            };
            this.pendingReveal = reveal;
            if (typeof requestAnimationFrame === 'function') {
                requestAnimationFrame(() => requestAnimationFrame(reveal));
            } else {
                setTimeout(reveal, 50);
            }
        }
    },

    threadLayout() {
        const thread = this.querySelector?.('.thread');
        if (!thread?.clientHeight || typeof thread.scrollTo !== 'function') {
            return null;
        }
        const heights = Array.from(this.querySelectorAll?.('.message') || [], node => node.clientHeight);
        return { thread, heights, offset: thread.scrollTop };
    },

    messageOffset(heights, index) {
        return heights.slice(0, index).reduce((offset, height) => offset + height, 0);
    },

    selectionBounds() {
        const layout = this.threadLayout();
        if (!layout) {
            return null;
        }
        const { thread, heights, offset } = layout;
        const index = this.data.selected < 0 ? this.data.history.length : this.data.selected - this.historyStart;
        const height = heights[index];
        if (!height) {
            return null;
        }
        const top = this.messageOffset(heights, index);
        return { thread, offset, top, bottom: top + height };
    },

    revealSelection(direction, animate) {
        const bounds = this.selectionBounds();
        if (!bounds) {
            return;
        }
        const { thread, offset, top, bottom } = bounds;
        const end = bottom - thread.clientHeight;
        const destination = end > top && direction !== 0
            ? (direction < 0 ? end : top)
            : Math.max(0, Math.min(Math.max(top, end), Math.max(Math.min(top, end), offset)));
        if (Math.abs(destination - offset) > 1) {
            thread.scrollTo({ top: destination, behavior: animate ? 'smooth' : 'instant' });
        }
    },

    scrollSelectedMessage(direction) {
        if (this.data.selected < 0) {
            return false;
        }
        const bounds = this.selectionBounds();
        if (!bounds) {
            return false;
        }
        const { thread, offset, top, bottom } = bounds;
        const end = bottom - thread.clientHeight;
        const edge = direction < 0 ? top : end;
        if (end <= top || (edge - offset) * direction <= 1) {
            return false;
        }
        const step = Math.max(1, Math.min(57, Math.floor(thread.clientHeight / 2)));
        const next = offset + direction * Math.min(step, Math.abs(edge - offset));
        thread.scrollTo({ top: next, behavior: 'smooth' });
        return true;
    },

    tapComposer() {
        if (this.data.selected < 0) {
            this.activateCursor();
        }
    },

    selectMessage(event) {
        if (this.data.recording || this.turn || this.demoReply != null || this.data.needsPairing) {
            return;
        }
        const index = Number(event.currentTarget?.dataset?.index ?? event.target?.dataset?.index);
        if (Number.isInteger(index) && this.chat[index]) {
            this.showHistory({ selected: index });
        }
    },

    selectedReply() {
        const message = this.chat[this.data.selected];
        return message && !message.taskAnswer ? {
            title: message.title || (message.role === 'user' ? 'You' : 'Agent'),
            content: message.content,
            taskQuestion: message.taskQuestion,
            taskId: message.taskId,
            completion: message.completion,
            citation: message.citation,
        } : null;
    },

    async readPreviewInput() {
        if (!this.visible || this.data.previewExpired || this.previewInputPoll) {
            return;
        }
        const controller = createCancellation();
        this.previewInputPoll = controller;
        try {
            if (!this.turn && !this.recognition && !this.data.recording && !this.data.cancellingDraft) {
                const client = taskClient(this.settings, controller.signal);
                const { text } = await client.previewInput();
                if (text && this.visible && !controller.aborted) {
                    const replyTo = this.selectedReply();
                    this.showHistory({ selected: -1, replyTo });
                    this.send(text, replyTo);
                }
            }
        } catch (error) {
            if (!controller.aborted) {
                if (error.status === 401) {
                    this.handleUnauthorized();
                } else {
                    this.setData({ chatStatus: error.message });
                }
            }
        } finally {
            this.previewInputPoll = null;
            if (this.visible && !this.data.previewExpired) {
                this.previewInputTimer = setTimeout(() => this.readPreviewInput(), 400);
            }
        }
    },

    activateCursor() {
        if (this.turn || this.demoReply != null || this.settings.devPreview) {
            return;
        }
        if (!this.data.recording && !this.recognition) {
            this.showHistory({ selected: -1, replyTo: this.selectedReply() });
        }
        if (this.demo) {
            this.recordDemo();
        } else {
            this.toggleVoice();
        }
    },

    onKeyUp(event) {
        if (!this.data.needsPairing && !this.data.recording && !this.recognition
            && (event.code === 'ArrowUp' || event.code === 'ArrowDown')) {
            event.preventDefault();
            if (!this.chat.length || this.turn || this.demoReply != null || this.pendingReveal) {
                return;
            }
            const direction = event.code === 'ArrowUp' ? -1 : 1;
            if (this.scrollSelectedMessage(direction)) {
                return;
            }
            const selected = this.data.selected < 0 ? this.chat.length : this.data.selected;
            const next = Math.max(0, Math.min(this.chat.length, selected + direction));
            if (next !== selected) {
                this.showHistory({ selected: next === this.chat.length ? -1 : next }, direction);
            }
            return;
        }
        if (event.code === 'Backspace' && this.data.selected >= 0) {
            event.preventDefault();
            this.showHistory({ selected: -1 }, 1);
            return;
        }
        if (event.code === 'Backspace' && this.data.recording) {
            event.preventDefault();
            this.cancelVoice(true);
        } else if (event.code === 'Backspace' && this.settings.devPreview) {
            event.preventDefault();
        } else if (event.code === 'Enter') {
            event.preventDefault();
            if (this.data.needsPairing) {
                this.pairSettings();
            } else {
                this.activateCursor();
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
        const replyTo = this.data.replyTo;
        const taskReply = Boolean(replyTo?.completion);
        const [input, reply] = taskReply
            ? ['Can you expand on that result?', replyTo.content]
            : replyTo
                ? ['Can you tell me more about that?', 'For a waterfront walk, start at English Bay and head toward Stanley Park.']
            : demoTurn(this.demoTurns);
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
            this.chat.push({ role: 'user', content: input, replyTo, taskAnswer: taskReply });
            this.showHistory({ chatStatus: taskReply ? 'Sent to Codex' : 'Thinking…' });
            this.demoReply = setTimeout(() => {
                this.demoReply = null;
                this.demoTurns += 1;
                let response = reply;
                if (!replyTo && this.demoTurns % 2 === 1) {
                    const id = 'demo_' + this.demoTurns;
                    const { label, output } = demoTask(this.demoTurns);
                    const timer = setTimeout(() => {
                        this.demoTasks.delete(id);
                        this.updateDemoBadges();
                        this.chat.push(completionMessage({
                            status: 'completed', goal: label, source_message: input, output,
                        }));
                        this.showHistory();
                    }, 12000);
                    this.demoTasks.set(id, { label, timer });
                    this.updateDemoBadges();
                    response = 'I started a task for ' + label.toLowerCase() + '.';
                }
                this.chat.push(taskReply
                    ? { role: 'assistant', content: response, title: replyTo.title, completion: true }
                    : { role: 'assistant', content: response });
                this.showHistory({ chatStatus: '' });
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
        if (this.turn || this.data.needsPairing || this.data.pairing || this.data.cancellingDraft) {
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
                    this.send(text, this.data.replyTo);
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
        const reset = { recording: false, cancellingDraft: false, draft: '', replyTo: null, dotWidth: 8, dotHeight: 8, chatStatus: '' };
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

    async sendTaskReply(client, content, replyTo) {
        if (replyTo.taskQuestion) {
            await client.answer(replyTo.taskQuestion, content);
            return;
        }
        let id = replyTo.taskId;
        if (!id) {
            const tasks = await client.listAll();
            const matches = tasks.filter(task => {
                if (!this.completionIds.has(task.id)) {
                    return false;
                }
                const message = completionMessage(task);
                return message.title === replyTo.title && message.content === replyTo.content
                    && message.citation === (replyTo.citation || '');
            });
            if (matches.length !== 1) {
                throw new Error('Could not identify the Codex task for this older message.');
            }
            id = matches[0].id;
        }
        await client.followUp(id, content);
    },

    async send(content, replyTo) {
        if (this.turn || this.data.needsPairing || this.data.previewExpired) {
            return;
        }
        const controller = createCancellation();
        let timedOut = false;
        const abortIdle = () => {
            timedOut = true;
            controller.abort();
        };
        let timeout = setTimeout(abortIdle, 90000);
        let lastRender = 0;
        this.turn = controller;
        const settings = this.settings;
        const chat = [...this.chat, { role: 'user', content, replyTo }];
        try {
            if (settings.devPreview) {
                this.setData({ previewError: '' });
            }
            const client = taskClient(settings, controller.signal, content);
            if (replyTo?.taskQuestion || replyTo?.completion) {
                this.setData({ replyTo: null, chatStatus: 'Sending to Codex…' });
                await this.sendTaskReply(client, content, replyTo);
                const answer = { role: 'user', content, replyTo, taskAnswer: true };
                this.saveConversation([...this.chat, answer]);
                this.showHistory({ chatStatus: 'Sent to Codex' });
                return;
            }
            this.saveConversation(chat);
            this.showHistory({ replyTo: null, chatStatus: 'Thinking…' });
            const reply = await runTurn(chat, settings, client, controller, text => {
                if (controller.aborted) {
                    return;
                }
                clearTimeout(timeout);
                timeout = setTimeout(abortIdle, 90000);
                if (text === this.streamedReply) {
                    return;
                }
                this.streamedReply = text;
                const now = Date.now();
                if (!text || now - lastRender >= 80) {
                    lastRender = now;
                    this.showHistory({ chatStatus: text ? '' : 'Thinking…' });
                }
            });
            if (!controller.aborted) {
                this.streamedReply = '';
                const updated = [...this.chat, { role: 'assistant', content: reply }];
                this.saveConversation(updated);
                this.showHistory({ chatStatus: '' });
            }
        } catch (error) {
            if (this.turn === controller && !this.data.needsPairing) {
                if (error.status === 401 && (settings.paired || settings.devPreview)) {
                    this.handleUnauthorized();
                } else {
                    const chatStatus = timedOut ? 'The model stopped responding.'
                        : controller.aborted ? 'Turn interrupted.' : error.message;
                    this.setData({ chatStatus, previewError: settings.devPreview ? chatStatus : '' });
                }
            }
        } finally {
            clearTimeout(timeout);
            if (this.turn === controller) {
                if (this.streamedReply) {
                    const partial = {
                        role: 'assistant', title: 'AGENT · Interrupted', content: this.streamedReply, interrupted: true,
                    };
                    this.streamedReply = '';
                    this.saveConversation([...this.chat, partial]);
                    this.showHistory();
                }
                this.turn = null;
                this.refreshTasks();
            }
        }
    },
};
</script>

<page>
    <view ink:if="{{needsPairing}}" class="pair_settings" bindtap="pairSettings">
        <text>Pairing required</text>
        <text>{{chatStatus || 'Generate a QR in the backend settings, then press Enter to scan.'}}</text>
        <text>{{pairing ? 'Scanning…' : 'Scan QR'}}</text>
    </view>
    <scroll-view ink:if="{{!needsPairing}}" class="thread history" scroll-y="true">
        <view ink:for="{{history}}" ink:key="index" data-index="{{item.index}}" bindtap="selectMessage"
            class="message {{selected == item.index ? 'selected' : ''}}">
            <text class="speaker">{{item.displayTitle}}</text>
            <view ink:if="{{item.replyTo}}" class="citation_row">
                <text>Replying:&#160;</text>
                <text class="citation">{{item.replyTo.content}}</text>
            </view>
            <text class="{{item.streaming ? 'streaming_text' : ''}}">{{item.content}}</text>
        </view>
        <view ink:if="{{selected == -1}}" class="message selected" bindtap="tapComposer">
            <view class="{{cancellingDraft ? 'draft_cancelling' : ''}}">
                <text class="speaker {{recording || cancellingDraft ? '' : 'composer_placeholder'}}">YOU</text>
                <view ink:if="{{replyTo &amp;&amp; (recording || cancellingDraft)}}" class="citation_row">
                    <text>Replying:&#160;</text>
                    <text class="citation">{{replyTo.content}}</text>
                </view>
                <view ink:if="{{recording || cancellingDraft}}" class="draft_row">
                    <view class="dot_slot">
                        <view class="record_dot" style="width: {{dotWidth}}px; height: {{dotHeight}}px;"></view>
                    </view>
                    <text class="draft_text">{{draft || 'Listening…'}}</text>
                </view>
                <view ink:if="{{!recording &amp;&amp; !cancellingDraft}}">
                    <text class="composer_placeholder">...</text>
                </view>
            </view>
        </view>
    </scroll-view>

    <view ink:if="{{!needsPairing &amp;&amp; !previewError &amp;&amp; badges.length}}" class="badges">
        <view ink:for="{{badges}}" ink:key="id" class="badge">
            <text>{{item.status}} · {{item.label}}</text>
        </view>
        <view ink:if="{{extraTasks}}" class="badge"><text>+{{extraTasks}}</text></view>
    </view>

    <view ink:if="{{previewExpired}}" class="badges">
        <view class="badge"><text>Preview session expired · Reload this tab</text></view>
    </view>

    <view ink:if="{{!previewExpired &amp;&amp; previewError}}" class="badges">
        <view class="badge"><text>{{previewError}}</text></view>
    </view>

    <view ink:if="{{!needsPairing &amp;&amp; !previewExpired}}" class="voice" bindtap="activateCursor">
        <text class="status">{{chatStatus || (recording ? 'Backspace to cancel' : (selected < 0 ? 'Enter · New message' : 'Enter · Reply'))}}</text>
    </view>
</page>

<style>
.thread {
    position: fixed;
    top: 42px;
    bottom: 44px;
    left: 0;
    right: 0;
}

.history {
    width: 100%;
    box-sizing: border-box;
    padding: 0 18px;
    color: #40ff5e;
    font-size: 16px;
    line-height: 19px;
}

.message {
    display: flex;
    flex-direction: column;
    border-left: 2px solid transparent;
    padding: 8px 0 8px 10px;
    transition: border-left-color 140ms ease-out;
}

.message.selected {
    border-left: 2px solid #40ff5e;
}

.composer_placeholder {
    opacity: 0.48;
}

.streaming_text {
    animation: stream_fade_in 220ms ease-out both;
}

@keyframes stream_fade_in {
    from { opacity: 0.2; }
    to { opacity: 1; }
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
    display: flex;
    flex-direction: column;
    padding: 18px;
    color: #40ff5e;
    font-size: 16px;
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
