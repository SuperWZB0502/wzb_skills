const liveReport = !!reportId && location.protocol === 'http:' && location.hostname === '127.0.0.1' &&
    document.querySelector('meta[name=pp-live]')?.content === reportId;
let turns = validAnalysis.history || [], currentTurn = '', sending = false, accepting = false, historyRevision;
let modelSettings;
let markdown;
function renderMessage(element, text) {
    if (!markdown) {
        markdown = markdownEngine({html:false, breaks:true, maxNesting:24}).disable('image');
        markdown.validateLink = url => /^https?:\/\//i.test(url);
        markdown.renderer.rules.link_open = (tokens,index,options,env,renderer) => {
            tokens[index].attrSet('rel','noopener noreferrer');
            tokens[index].attrSet('target','_blank');
            return renderer.renderToken(tokens,index,options);
        };
    }
    element.classList.add('pp-markdown');
    try { element.innerHTML = markdown.render(text); }
    catch { element.textContent = text; }
}

function showHistoryForSelection() {
    if (liveReport || accepting || !turns.length) return;
    const selected = root.dataset.ready === 'true' && rangeSelection?.issue;
    const boxes = selected && selected.direction === activeDirection ? [selected] : issueHits.map(hit => hit.box);
    const match = turns.slice().reverse().find(turn => turn.locations?.some(location =>
        boxes.some(box => (!location.direction || box.direction === location.direction) &&
            (!location.instance || location.instance === box.id) && (!location.domain || location.domain === box.domain) &&
            box.step === location.step && box.start < location.end && box.end > location.start &&
            location.lanes.some(([rank,kind]) => rank === box.rank && kind === box.kind))));
    currentTurn = match?.id || (activeDirection ? '' : turns.at(-1).id);
    renderTurns();
    if (activeDirection && !match) q('turns').textContent = '该方向暂无匹配的历史会话';
}

function renderTurns() {
    const menu = q('history'), container = q('turns');
    const sameTurn = container.dataset.turn === currentTurn;
    const previousTop = container.scrollTop;
    const follow = !sameTurn || container.scrollHeight - container.clientHeight - previousTop < 24;
    const expanded = new Map(Array.from(container.querySelectorAll('details'), node => [node.dataset.task,node.open]));
    container.dataset.turn = currentTurn;
    const labels = {queued:'排队中',running:'分析中',cancelled:'已停止',timeout:'已超时',done:'已完成',failed:'分析失败'};
    const byId = new Map(turns.map(turn => [turn.id,turn]));
    const options = [new Option(liveReport || accepting?'新会话':'历史会话','')];
    for (const turn of turns.slice().reverse()) {
        const scope = turn.locations?.[0];
        const title = scope ? `Step ${scope.step} · Rank ${scope.lanes[0][0]} · ${scope.start.toFixed(1)} μs` : turn.text.slice(0,42);
        options.push(new Option(`${labels[turn.status]} · ${title}`,turn.id));
    }
    menu.replaceChildren(...options);
    menu.value = currentTurn;
    container.replaceChildren();
    const selected = byId.get(currentTurn), chain = [], visited = new Set();
    for (let turn = selected; turn && !visited.has(turn.id); turn = byId.get(turn.parent)) {
        visited.add(turn.id); chain.unshift(turn);
    }
    for (const turn of chain) {
        const question = document.createElement('article'), reply = document.createElement('article');
        question.dataset.role = 'user';
        question.setAttribute('aria-label','你');
        reply.dataset.role = 'agent';
        reply.setAttribute('aria-label','Agent');
        const scope = turn.locations?.[0];
        const title = scope?.direction && directions[scope.direction] ? directions[scope.direction][0] + ' ' + scope.domain + '\n' : '';
        renderMessage(question, title + turn.text.split('\n').filter(line => !line.startsWith('证据范围: ')).join('\n'));
        if (turn.progress?.length) {
            const details = document.createElement('details'), title = document.createElement('summary');
            const steps = document.createElement('ol');
            details.dataset.task = turn.id;
            details.open = expanded.get(turn.id) ?? turn.status !== 'done';
            title.textContent = `分析进展 · ${turn.progress.length} 条`;
            for (const step of turn.progress) {
                const item = document.createElement('li');
                const time = new Date(step.at.replace(' ','T') + 'Z').toLocaleTimeString('zh-CN',{hour12:false});
                item.textContent = `${time}  ${step.text}`;
                steps.append(item);
            }
            details.append(title,steps);
            reply.append(details);
        }
        const body = document.createElement('div');
        body.className = 'reply-body';
        renderMessage(body, turn.answer || labels[turn.status]);
        if (turn.refs?.length) body.append('事件：' + turn.refs.join('、'));
        reply.append(body);
        container.append(question,reply);
    }
    container.scrollTop = follow ? container.scrollHeight : previousTop;
    q('stop-task').hidden = !accepting || !['queued','running'].includes(selected?.status);
    q('archive').hidden = !liveReport || !turns.some(turn => turn.status === 'done');
}

async function requestAnalysis(action, body) {
    if (!liveReport) throw new Error('离线报告不能发起请求');
    const options = body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {};
    if (action === 'ask' && modelSettings) options.headers['X-Model-Version'] = modelSettings.version;
    const response = await fetch(`/api/${reportId}/${action}`,{...options,cache:'no-store'});
    if (action === 'settings' && !response.ok) throw new Error((await response.json()).error || '无法更新配置');
    if (response.status === 409) throw new Error('模型配置已变更，请刷新页面后重试');
    if (!response.ok) throw new Error(response.status===400?'请检查区间引用、敏感信息和消息长度':'服务不可用，请检查连接和任务状态');
    return response.json();
}

function setAgentState(state, backend) {
    accepting = ['ready','busy','wake'].includes(state);
    q('agent-notice').hidden = !['offline','unconfigured'].includes(state);
    q('history').hidden = !accepting && !turns.length;
    q('connection').textContent = {ready:backend ? `${backend} · 按需启动` : '当前 Agent 已连接',
        unconfigured:'尚未配置模型',changed:'其他页面已更改模型，请刷新后再提问',
        busy:`${backend || '当前 Agent'} 分析中 · 可排队`,wake:'按需唤醒当前 Agent',
        offline:liveReport?'等待当前 Agent 接收 · 只读':'Agent 辅助分析未开启',disconnected:'连接断开 · 正在重连'}[state];
    q('question').hidden = q('ask').hidden = !accepting;
    if (q('send-range').hidden === accepting) {
        q('send-range').hidden = !accepting;
        if (root.dataset.ready === 'true') positionZoomButton();
    }
}

async function watchAnalysis() {
    try {
        const requestedVersion = modelSettings?.version;
        const state = await requestAnalysis('state?revision=' + (historyRevision ?? ''));
        if (requestedVersion && requestedVersion !== modelSettings.version) return void setTimeout(watchAnalysis,100);
        if (modelSettings && !modelSettings.sync(state.settings)) {
            setAgentState('changed');
            return;
        }
        setAgentState(state.agent,state.backend);
        const selector = q('chat-skill');
        const names = state.skills || [];
        if (selector.dataset.names !== JSON.stringify(names)) {
            selector.dataset.names = JSON.stringify(names);
            selector.replaceChildren(new Option('本轮不调用 Skill',''), ...names.map(name=>new Option(name,name)));
        }
        selector.hidden = !names.length || !accepting;
        if (state.turns && !sending) {
            const initial = historyRevision === undefined;
            historyRevision = state.revision;
            turns = state.turns;
            if (initial && !currentTurn) currentTurn = turns.at(-1)?.id || '';
            renderTurns();
        }
    } catch { setAgentState('disconnected'); }
    setTimeout(watchAnalysis,1200);
}

async function sendAnalysis(text, fromRange) {
    if (!liveReport || !accepting || sending || !text.trim()) return;
    sending = q('ask').disabled = q('send-range').disabled = true;
    q('chat-error').textContent = '';
    showAnalysisTab(true);
    try {
        const parent = turns.find(turn => turn.id === currentTurn && turn.status === 'done')?.id || '';
        const selected = q('chat-skill').value;
        const question = selected && !text.startsWith('/skill ') ? `/skill ${selected}\n${text}` : text;
        const result = await requestAnalysis('ask',{text:question,parent});
        q('chat-skill').value = '';
        if (!fromRange && q('question').value === text) q('question').value = '';
        currentTurn = result.id;
        turns.push(result);
        renderTurns();
    } catch (error) { q('chat-error').textContent = error.message; }
    finally { sending = q('ask').disabled = q('send-range').disabled = false; }
}

function initializeChat() {
    const style = document.createElement('style');
    style.textContent = `
    .analysis-dock .pp-markdown,.analysis-dock article.pp-markdown{white-space:normal;min-width:0;max-width:100%;overflow-wrap:anywhere;line-height:1.65;font-size:14px}
    .analysis-dock .pp-markdown :is(p,ul,ol,pre,blockquote,table,h1,h2,h3,h4,h5,h6){margin:8px 0;line-height:1.6}
    .analysis-dock .pp-markdown :is(h1,h2,h3,h4,h5,h6){font-size:15px;color:inherit;font-weight:650}
    .analysis-dock .pp-markdown :is(ul,ol){padding-left:1.4em}
    .analysis-dock .pp-markdown :is(pre,table){display:block;width:100%;max-width:100%;overflow:auto;overscroll-behavior:contain;position:static}
    .analysis-dock .pp-markdown code{font:13px/1.5 ui-monospace,monospace;background:#173e5010;padding:1px 3px;border-radius:3px}
    .analysis-dock .pp-markdown pre{white-space:pre;overflow-wrap:normal;background:#f1f5f8;color:#21374b;padding:8px;border-radius:5px;box-sizing:border-box}
    .analysis-dock .pp-markdown pre code{background:none;padding:0}
    .analysis-dock .pp-markdown table{border-collapse:collapse;min-width:0;table-layout:auto}
    .analysis-dock .pp-markdown :is(td,th){position:static;border:1px solid #c7d7de;background:#fff;color:#203547;font-size:13px;padding:4px 8px;white-space:nowrap}
    .analysis-dock .pp-markdown th{background:#eaf1f5;font-weight:600}
    .analysis-dock .pp-markdown blockquote{padding-left:9px;border-left:3px solid #6ca69f}
    .analysis-dock .pp-markdown a{color:inherit;text-decoration:underline}
    .analysis-dock .pp-markdown>:first-child{margin-top:0}.analysis-dock .pp-markdown>:last-child{margin-bottom:0}
    .analysis-dock [data-pp=agent-notice]{font-size:14px;line-height:1.7;color:#385268;max-height:56vh;overflow:auto}
    .analysis-dock [data-pp=agent-notice] button{margin-top:10px}
    .analysis-dock [data-pp=turns] article{min-width:0;overflow:hidden}`;
    document.head.append(style);
    const notice = document.createElement('div');
    notice.dataset.pp = 'agent-notice';
    notice.hidden = true;
    notice.innerHTML = '<b>Agent 辅助分析未开启</b><ol><li>离线报告不支持在线会话。</li><li>保存 Profiling 的机器需支持安装并启动 Codex Agent。</li><li>需自行提供符合所在环境安全要求的模型服务。</li></ol>';
    if (modelSettings) {
        const configure = document.createElement('button');
        configure.textContent = '配置模型服务';
        configure.onclick = () => dock.querySelector('.gateway-settings').click();
        notice.append(configure);
    }
    q('connection').after(notice);
    q('chat-tab').hidden = false;
    q('chat-tab').onclick = () => showAnalysisTab(true);
    q('history').onchange = () => { currentTurn = q('history').value; renderTurns(); };
    if (!liveReport) {
        setAgentState('offline');
        if (turns.length) showHistoryForSelection();
        return;
    }
    const skillSelector = document.createElement('select');
    skillSelector.dataset.pp = 'chat-skill';
    skillSelector.setAttribute('aria-label','本轮分析 Skill');
    skillSelector.hidden = true;
    q('question').before(skillSelector);
    q('ask').onclick = () => sendAnalysis(q('question').value,false);
    q('send-range').onclick = () => {
        if (zoomableSelection()) sendAnalysis(selectionText() + '\n分析一下这段区间的代码功能，性能问题和优化方案',true);
    };
    q('stop-task').onclick = async () => {
        try { await requestAnalysis('cancel',{id:currentTurn}); }
        catch (error) { q('chat-error').textContent = error.message; }
    };
    q('archive').onclick = () => {
        const count = turns.filter(turn => turn.status === 'done').length;
        if (confirm(`导出本报告全部 ${count} 条已完成问答、定位及分析建议？请确认可分享。`)) {
            const link = document.createElement('a');
            link.download = 'analysis.html'; link.href = `/api/${reportId}/archive?revision=${historyRevision}`; link.click();
        }
    };
    if (liveReport) watchAnalysis();
}
