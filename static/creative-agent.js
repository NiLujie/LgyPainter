/* 三角色创作工作流：服务端保存需求、授权和审校结果。 */
(() => {
  let session = null, timer = null, catalog = null, config = null, dirty = false, acting = false;
  const prefix = '/api/agent/sessions/';
  const stages = {interview:'需求采访 · 补充必要信息', brief_ready:'需求单就绪 · 等待确认',
    constructing:'七层构造 · 正在生成', reviewing:'独立审校 · 检查需求边界',
    samples_ready:'样例已审校 · 确认方向后可继续', review_pending:'草稿已修改 · 需要重新审校',
    review_failed:'存在未通过项 · 请查看问题', ready:'审校通过 · 等待人工核验', submitted:'任务已提交'};
  const panel = () => $('#creativeAgent');
  let historyOffset = 0;
  async function history(reset = true) {
    const offset = reset ? 0 : historyOffset;
    const result = await api(`/api/agent/sessions?limit=30&offset=${offset}`);
    if (reset) $('#agentHistoryList').replaceChildren();
    for (const item of result.items) {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'agent-history-item';
      button.dataset.sessionId = item.id;
      button.setAttribute('aria-current', String(item.id === session?.id));
      button.textContent = `${item.title} · ${stages[item.stage] || item.stage}${item.busy ? ' · 处理中' : ''}`;
      button.onclick = () => action(async () => {
        if ($('#agentInput').value.trim() && !window.confirm('当前输入尚未发送，切换后将清空。继续切换吗？')) return;
        await save(); dirty = false;
        render(await api(prefix + item.id));
        localStorage.setItem('lgypainter_agent_session', session.id);
        $('#agentInput').value = ''; $('#agentHistory').open = false;
        $('#agentInput').focus();
      });
      $('#agentHistoryList').append(button);
    }
    historyOffset = offset + result.items.length;
    $('#agentHistoryMore').hidden = !result.has_more;
  }
  const report = error => { $('#agentError').textContent = error.message; };
  async function action(work) {
    if (acting) return;
    acting = true; controls();
    try { await work(); } catch (error) { report(error); }
    finally { acting = false; controls(); }
  }
  function request(path, method, body) { return api(path, {method, ...(body ? {body:JSON.stringify(body)} : {})}); }
  function controls() {
    const busy = Boolean(acting || session?.busy || session?.submitting);
    $$('#agentDraft input, #agentDraft select, #agentDraft textarea, #agentDraft button, #agentMode, #agentConfirm, #agentSend, #agentNew').forEach(el => el.disabled = busy);
    $('#agentStop').hidden = !session?.busy;
    $('#agentConfirm').disabled = busy || !session?.brief || session.stage === 'interview' || session.brief.questions.length > 0;
    $('#agentSubmit').disabled = busy || dirty || session?.stage !== 'ready';
    if (session?.stage === 'submitted') $$('#agentDraft input, #agentDraft select, #agentDraft textarea, #agentDraft button').forEach(el => el.disabled = true);
    $$('#agentHistoryList button, #agentHistoryMore').forEach(el => el.disabled = acting);
    $('#agentExpand').disabled = busy || !session?.confirmed_hash;
    $('#agentSend').textContent = session?.busy ? '正在处理…' : '发送需求';
    $('#agentSend').disabled = busy || !config?.configured;
    $('#agentConfirm').textContent = $('#agentMode').value === 'auto' ? '确认需求，审校后自动生成' : '确认需求并生成样例';
  }
  function modelFields(draft = {}) {
    const video = $('#agentMedia').value === 'video';
    const models = video ? catalog.video_models : catalog.image_models;
    $('#agentModel').innerHTML = Object.entries(models).map(([id, spec]) => `<option value="${escapeHtml(id)}">${escapeHtml(spec.label)}</option>`).join('');
    if (models[draft.model]) $('#agentModel').value = draft.model;
    options(draft);
  }
  function options(draft = {}) {
    const video = $('#agentMedia').value === 'video';
    const spec = (video ? catalog.video_models : catalog.image_models)[$('#agentModel').value];
    function fill(id, values, selected) {
      $(id).innerHTML = values.map(value => `<option value="${escapeHtml(value)}">${escapeHtml(value || '不适用')}</option>`).join('');
      if (values.includes(selected)) $(id).value = selected;
    }
    fill('#agentSize', spec.sizes, draft.size);
    fill('#agentResolution', spec.resolutions?.length ? spec.resolutions : [''], draft.resolution);
    fill('#agentFps', spec.fps?.length ? spec.fps : [''], draft.fps);
    $('#agentSeconds').value = draft.seconds || (Array.isArray(spec.seconds) ? spec.seconds[0] : spec.seconds?.min) || 10;
    ['#agentSeconds','#agentResolution','#agentFps'].forEach(id => $(id).closest('label').hidden = !video);
    $('#agentPrice').textContent = `参考单价：${spec.price}。按服务商实际账单结算。`;
  }
  function renderBrief(data) {
    $('#agentBrief').hidden = !data.brief;
    if (!data.brief) return;
    const b = data.brief, d = b.task;
    const rows = [['目标',b.goal], ['计划',`${d.title} · ${d.model} · ${d.size}${d.media_type === 'video' ? ` · ${d.seconds}秒 · ${d.resolution}` : ''}\n${d.target_count}条提示词 × 每条${d.count_per_prompt}个 = ${d.target_count*d.count_per_prompt}个生成项`],
      ...Object.entries(config.layers).map(([key,label])=>[label,b.layers[key] || '未限定']),
      ['锁定要求',b.locked.join('\n') || '无额外要求'],
      ['允许变化',Object.entries(b.variable_pools).map(([key,values])=>`${key}：${values.join(' / ')}`).join('\n') || '按需求合理发挥'],
      ['禁止画面内容',b.forbidden_visuals.join('\n') || '无额外要求'],
      ['不描述的词',b.omit_terms.join('、') || '无额外要求'],
      ['推荐的默认设定',b.assumptions.join('\n') || '无'], ['待澄清',b.questions.join('\n') || '信息已足够，可确认']];
    $('#agentBriefContent').innerHTML = `<dl class="agent-brief-list">${rows.map(([label,value])=>`<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`).join('')}</dl>`;
    $('#agentBriefState').textContent = data.confirmed_hash ? '已确认' : '待确认';
    $('#agentConfirmSummary').textContent = `${d.title} · ${d.model} · ${d.size} · ${d.target_count} 条提示词 × 每条 ${d.count_per_prompt} 个，共 ${d.target_count*d.count_per_prompt} 个${d.media_type === 'video' ? '视频' : '图片'}`;
  }
  function render(data) {
    const foldBrief = session?.id !== data.id ||
      Boolean(data.busy && data.confirmed_hash && !session?.busy);
    session = data;
    if (foldBrief) $('#agentBrief').open = false;
    const messagesChanged = $('#agentMessages').dataset.messages !== JSON.stringify(data.messages);
    const messages = data.messages.length ? data.messages : [{role:'assistant', speaker:'interview', content:'告诉我你想生成什么、用于哪里，以及大约需要多少张图片或多少个视频。缺少的细节我们可以逐步确认。'}];
    if (messagesChanged) $('#agentMessages').replaceChildren(...messages.map(message => {
      const div = document.createElement('div'); div.className = `agent-message ${message.role}`;
      const user = message.role === 'user';
      // Older assistant messages are interview replies; speaker is optional for compatibility.
      const interview = !user && (!message.speaker || message.speaker === 'interview');
      const avatar = document.createElement('span'); avatar.className = 'agent-avatar'; avatar.setAttribute('aria-hidden','true');
      avatar.textContent = user ? '●' : interview ? '访' : '✦';
      const bubble = document.createElement('div'); bubble.className = 'agent-bubble';
      const label = document.createElement('strong'); label.textContent = user ? '你' : interview ? '需求采访' : '创作助手';
      const text = document.createElement('div'); text.textContent = message.content;
      bubble.append(label,text); div.append(avatar,bubble); return div;
    }));
    $('#agentMessages').dataset.messages = JSON.stringify(data.messages);
    $('#agentStage').textContent = `✦ 创作助手 · ${stages[data.stage] || '请补充需求'}`;
    $('#agentError').textContent = data.error || '';
    renderBrief(data);
    const questions = data.brief?.questions || [];
    $('#agentQuestions').hidden = !questions.length;
    $('#agentQuestionList').replaceChildren(...questions.map(question => { const li = document.createElement('li'); li.textContent = question; return li; }));
    const complete = Boolean(data.brief && data.stage !== 'interview' && !questions.length);
    $('#agentConfirmation').hidden = !complete || Boolean(data.confirmed_hash) || Boolean(data.batch_id);
    $('#agentDraft').hidden = !complete;
    $('#agentMode').value = data.mode || 'manual';
    if (data.draft && !dirty) {
      const d = data.draft;
      $('#agentTitle').value = d.title; $('#agentMedia').value = d.media_type;
      modelFields(d); $('#agentTarget').value = d.target_count; $('#agentCount').value = d.count_per_prompt;
      $('#agentPrompts').value = d.prompts.join('\n');
    }
    if (data.draft) $('#agentProgress').textContent = `${data.draft.prompts.length} / ${data.draft.target_count} 条`;
    const records = Object.values(data.records || {}), failed = records.filter(r=>r.status === 'failed');
    $('#agentReviewSummary').textContent = `已通过 ${records.filter(r=>r.status==='passed').length} 条 · 待审 ${records.filter(r=>r.status==='pending').length} 条 · 未通过 ${failed.length} 条。修改提示词后需保存并重新审校。`;
    $('#agentReviewIssues').innerHTML = failed.map(r=>`<div class="agent-review-issue">第${r.id}条：${escapeHtml(r.issues.join('；'))}</div>`).join('');
    controls();
    $$('#agentHistoryList button').forEach(button => button.setAttribute('aria-current',String(button.dataset.sessionId === data.id)));
    $('#agentTask').hidden = !data.batch_id;
    if (data.batch_id) updateTask().catch(report);
  }
  async function updateTask() {
    const batch = await api(`/api/batches/${session.batch_id}`);
    $('#agentTaskStatus').textContent = `${batch.title} · ${statusLabel(batch.status)} · ${batch.succeeded}/${batch.total}成功`;
  }
  async function poll() {
    if (!session || panel().hidden || acting) return;
    try {
      if (session.busy) render(await api(prefix + session.id));
      else if (session.batch_id) await updateTask();
    } catch (error) { report(error); }
  }
  async function save() {
    if (!dirty) return;
    if (!session?.draft) throw new Error('请先完成需求采访');
    const draft = {...session.draft, title:$('#agentTitle').value.trim(), media_type:$('#agentMedia').value,
      model:$('#agentModel').value, size:$('#agentSize').value,
      prompts:$('#agentPrompts').value.split('\n').map(p=>p.trim()).filter(Boolean),
      target_count:Number($('#agentTarget').value), count_per_prompt:Number($('#agentCount').value),
      seconds:Number($('#agentSeconds').value), resolution:$('#agentResolution').value,
      fps:$('#agentFps').value ? Number($('#agentFps').value) : null};
    const saved = await request(prefix + session.id + '/draft','PUT',{draft, revision:session.revision});
    dirty = false; render(saved);
  }
  function showSettings(show) {
    $('#agentSettingsPanel').hidden = !show;
    $('#agentSettingsToggle').setAttribute('aria-expanded', String(show));
    if (!show) $('#agentKey').value = '';
  }
  function configurationSettings() {
    $('#agentKeyNotice').hidden = config.configured;
    showSettings(!config.configured);
  }
  async function open() {
    panel().hidden = false; document.body.classList.add('agent-open');
    $('#agentToggle').setAttribute('aria-expanded','true');
    catalog = state.config || await api('/api/config'); config = await api('/api/agent/config'); configurationSettings();
    const sid = localStorage.getItem('lgypainter_agent_session');
    if (!session && sid) {
      try { session = await api(prefix + sid); } catch(error) { if(error.message !== '对话不存在') throw error; }
    }
    if (!session) session = await request('/api/agent/sessions','POST');
    localStorage.setItem('lgypainter_agent_session',session.id); render(session);
    await history();
    $(config.configured ? '#agentInput' : '#agentKey').focus(); if (!timer) timer = setInterval(poll,1800);
  }
  function close() {
    panel().hidden = true; document.body.classList.remove('agent-open');
    $('#agentToggle').setAttribute('aria-expanded','false'); $('#agentToggle').focus();
  }
  async function confirmation(d, automatic=false) {
    const models = d.media_type === 'image' ? catalog.image_models : catalog.video_models;
    const promise = confirmCreation({title:d.title, model:models[d.model].label,
      settings:`${d.size}${d.media_type==='video' ? ` · ${d.seconds}秒 · ${d.resolution}` : ''}`,
      promptCount:d.target_count, total:d.target_count*d.count_per_prompt,
      media:d.media_type==='image'?'图片':'视频', price:models[d.model].price});
    if (automatic) $('#createConfirmSummary').textContent += ' 本次确认将授权助手构造全部提示词、独立审校，并在全部通过后自动提交以上任务。';
    return promise;
  }
  document.addEventListener('DOMContentLoaded',()=>{
    $('#agentHistory').addEventListener('toggle', () => { if ($('#agentHistory').open) action(() => history()); });
    $('#agentHistoryMore').onclick = () => action(() => history(false));
    $('#agentAnswer').onclick = () => $('#agentInput').focus();
    $('#agentToggle').onclick=()=>panel().hidden?action(open):close(); $('#agentClose').onclick=close;
    panel().addEventListener('keydown',e=>{if(e.key==='Escape'&&!acting)close();});
    $('#agentDraft').addEventListener('input',()=>{dirty=true; controls();});
    $('#agentMedia').onchange=()=>modelFields(); $('#agentModel').onchange=()=>options();
    $('#agentMode').onchange=controls;
    $('#agentSettingsToggle').onclick=()=>{
      showSettings(!config?.configured || $('#agentSettingsPanel').hidden);
      if (!$('#agentSettingsPanel').hidden) $('#agentKey').focus();
    };
    $('#agentSettingsForm').onsubmit=e=>{e.preventDefault();action(async()=>{
      config=await request('/api/agent/config','PUT',{api_key:$('#agentKey').value}); $('#agentKey').value='';
      configurationSettings(); $('#agentInput').focus(); toast('DeepSeek Key已保存','success');
    });};
    $('#agentChatForm').onsubmit=e=>{e.preventDefault();action(async()=>{
      if (!config?.configured) { showSettings(true); $('#agentKey').focus(); return; }
      await save(); const message=$('#agentInput').value.trim(); if(!message)return;
      render(await request(prefix+session.id+'/messages','POST',{message})); $('#agentInput').value='';
    });};
    $('#agentConfirm').onclick=()=>action(async()=>{
      await save(); const mode=$('#agentMode').value;
      if(mode==='auto'&&!await confirmation(session.brief.task,true))return;
      render(await request(prefix+session.id+'/confirm','POST',{revision:session.revision,mode}));
    });
    $('#agentSave').onclick=()=>action(async()=>{await save();toast('草稿已保存','success');});
    $('#agentExpand').onclick=()=>action(async()=>{await save();render(await request(prefix+session.id+'/expand','POST'));});
    $('#agentStop').onclick=()=>action(async()=>render(await request(prefix+session.id+'/stop','POST')));
    $('#agentNew').onclick=()=>action(async()=>{await save();dirty=false;render(await request('/api/agent/sessions','POST'));localStorage.setItem('lgypainter_agent_session',session.id);});
    $('#agentApply').onclick=()=>action(async()=>{
      await save(); const d=session.draft,video=d.media_type==='video'; switchView(video?'video':'create');
      $(video?'#videoModel':'#quickModel').value=d.model; $(video?'#videoModel':'#quickModel').dispatchEvent(new Event('change'));
      $(video?'#videoTitle':'#imageTitle').value=d.title; $(video?'#videoPrompts':'#batchPrompts').value=d.prompts.join('\n');
      $(video?'#videoSize':'#quickSize').value=d.size; $(video?'#videoCount':'#quickCount').value=d.count_per_prompt;
      if(video){$('#videoSeconds').value=d.seconds;$('#videoResolution').value=d.resolution;if(d.fps)$('#videoFps').value=d.fps;}
      (video?updateVideoEstimate:updateImageEstimate)();close();
    });
    $('#agentSubmit').onclick=()=>action(async()=>{
      await save(); if(!await confirmation(session.draft))return;
      await request(prefix+session.id+'/submit','POST',{revision:session.revision});
      render(await api(prefix+session.id));toast('任务已创建','success');
    });
    $('#agentTaskOpen').onclick=()=>{if(session.batch_id){close();switchView('tasks');openBatch(session.batch_id);}};
  });
})();
