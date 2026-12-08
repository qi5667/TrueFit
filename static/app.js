(() => {
  const S = {
    sessionId: 'tf_' + Math.random().toString(36).slice(2, 10),
    step: 0, // 0=Landing, 1=Upload, 2=Workspace, 3=Interview Prep
    maxStep: 1,
    jdMode: 'text',
    jdImageFile: null,
    originalResumeText: '',
    jdInfo: null,
    diag: null,
    resumeHistory: [],
    editCount: 0,
    allExtractedFacts: [],
    activeExpId: null,
    deep: { history: [], extracted_facts: [], skipped_dimensions: [], turn: 0, max_turns: 3, status: 'idle', quick_hints: [] },
    deepRewrite: null,
    chatEditHistory: [],
    prepQuestions: null,
    prepChatHistory: [],
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

  // ---------- Tactile Micro-Interactions ----------
  function bindMicroUX() {
    document.addEventListener('pointerdown', (e) => {
      const btn = e.target.closest('.btn-tactile');
      if (!btn || btn.disabled) return;
      const r = btn.getBoundingClientRect();
      const sz = Math.max(r.width, r.height);
      const rip = document.createElement('span');
      rip.className = 'ripple';
      rip.style.width = rip.style.height = sz + 'px';
      rip.style.left = (e.clientX - r.left - sz / 2) + 'px';
      rip.style.top = (e.clientY - r.top - sz / 2) + 'px';
      btn.appendChild(rip);
      setTimeout(() => rip.remove(), 480);
    });

    if (window.matchMedia('(pointer: fine)').matches) {
      document.querySelectorAll('[data-spotlight]').forEach((card) => {
        card.addEventListener('pointermove', (e) => {
          const r = card.getBoundingClientRect();
          card.style.setProperty('--mx', (e.clientX - r.left) + 'px');
          card.style.setProperty('--my', (e.clientY - r.top) + 'px');
        });
      });
      document.querySelectorAll('[data-magnetic]').forEach((el) => {
        el.addEventListener('pointermove', (e) => {
          const r = el.getBoundingClientRect();
          const dx = (e.clientX - (r.left + r.width / 2)) * 0.1;
          const dy = (e.clientY - (r.top + r.height / 2)) * 0.14;
          el.style.transform = `translate(${dx.toFixed(1)}px, ${dy.toFixed(1)}px)`;
        });
        el.addEventListener('pointerleave', () => { el.style.transform = ''; });
      });

      // Humanized 3D subtle tilt on landing mascot
      const stage = $('mascotStage');
      const hero = $('mascotHero');
      if (stage && hero) {
        stage.addEventListener('pointermove', (e) => {
          const r = stage.getBoundingClientRect();
          const rx = ((e.clientY - r.top) / r.height - 0.5) * -10;
          const ry = ((e.clientX - r.left) / r.width - 0.5) * 10;
          hero.style.transform = `rotateX(${rx.toFixed(1)}deg) rotateY(${ry.toFixed(1)}deg)`;
        });
        stage.addEventListener('pointerleave', () => { hero.style.transform = ''; });
      }
    }

    // Interactive warm click-boop Easter egg on Mascot 小真
    const mascot = $('mascotHero');
    const speech = $('mascotSpeech');
    const greetings = [
      '别紧张，你的经历其实很闪光 ✨',
      '每一段认真走过的路，都有它的价值',
      '准备好啦？点左边按钮我们出发吧 →',
      '放心，我绝不瞎编，只讲真实的你',
      '投实习辛苦啦，小真一直陪着你 🧡',
    ];
    let gIdx = 0;
    if (mascot && speech) {
      mascot.addEventListener('click', () => {
        mascot.classList.remove('boop');
        void mascot.offsetWidth;
        mascot.classList.add('boop');
        speech.textContent = greetings[gIdx % greetings.length];
        gIdx += 1;
        speech.classList.add('pop');
        setTimeout(() => speech.classList.remove('pop'), 260);
      });
    }
  }

  let toastT;
  function toast(msg) {
    const el = $('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastT);
    toastT = setTimeout(() => el.classList.remove('show'), 2500);
  }

  let loadCycleT = null;
  function loading(on, messages = ['小真正在细读你的经历...'], sub = '严格守住零编造红线，为你提炼真诚有力的表达') {
    clearInterval(loadCycleT);
    const arr = Array.isArray(messages) ? messages : [messages];
    $('loaderMsg').textContent = arr[0];
    $('loaderSub').textContent = sub;
    $('loader').classList.toggle('hidden', !on);
    if (on && arr.length > 1) {
      let i = 0;
      loadCycleT = setInterval(() => {
        i = (i + 1) % arr.length;
        $('loaderMsg').textContent = arr[i];
      }, 2800);
    }
  }

  function telemetry(event, payload = {}) {
    fetch('/api/telemetry', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ session_id: S.sessionId, event, payload }),
    }).catch(() => {});
  }

  // ---------- Navigation (Step 0 Landing + Steps 1-3) ----------
  function goStep(step) {
    S.step = step;
    if (step > S.maxStep) S.maxStep = step;

    document.querySelectorAll('.view').forEach((v) => v.classList.remove('active'));
    $(`step-${step}`).classList.add('active');

    const nav = $('stepNav');
    nav.classList.toggle('hidden', step === 0);

    if (step >= 1) {
      document.querySelectorAll('.step-btn').forEach((b) => {
        const s = Number(b.dataset.step);
        b.disabled = s > S.maxStep;
        b.classList.toggle('active', s === step);
        b.classList.toggle('done', s < step);
      });
      $('stepPill').style.transform = `translateX(${(step - 1) * 100}%)`;
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  document.querySelectorAll('.step-btn').forEach((b) => {
    b.addEventListener('click', () => {
      const s = Number(b.dataset.step);
      if (s <= S.maxStep) {
        if (s === 3 && !S.prepQuestions) loadInterviewPrep();
        else goStep(s);
      }
    });
  });

  $('brandHome').addEventListener('click', () => goStep(0));
  $('btnEnterApp').addEventListener('click', () => goStep(1));
  $('btnLandingSample').addEventListener('click', async () => {
    try {
      const r = await fetch('/api/instant-demo');
      const d = await r.json();
      $('resumeText').value = d.resume_text;
      $('resumeCount').textContent = `${d.resume_text.length} 字`;
      $('jdText').value = d.jd_text;
      S.originalResumeText = d.resume_text;
      S.jdInfo = d.jd_info;
      S.diag = d;
      S.resumeHistory = [];
      S.editCount = 0;
      S.prepQuestions = null;
      S.maxStep = 3;
      renderWorkspace();
      switchCopilotTab('diag');
      goStep(2);
      toast('已秒开真实示例！试试悬停右侧简历或切到「对话改稿」');
    } catch (err) { toast('示例加载失败'); }
  });

  // ---------- Left Copilot 3-Tab Switch ----------
  function switchCopilotTab(tabName) {
    const order = ['diag', 'deep', 'chat'];
    const idx = order.indexOf(tabName);
    $('copilotThumb').style.transform = `translateX(${idx * 100}%)`;
    document.querySelectorAll('.ctab').forEach((t) => t.classList.toggle('active', t.dataset.tab === tabName));
    document.querySelectorAll('.pane-body').forEach((p) => p.classList.remove('active'));
    $(`pane-${tabName}`).classList.add('active');
  }
  document.querySelectorAll('.ctab').forEach((t) => {
    t.addEventListener('click', () => switchCopilotTab(t.dataset.tab));
  });

  // ---------- Step 1: Inputs ----------
  $('resumeText').addEventListener('input', () => {
    $('resumeCount').textContent = `${$('resumeText').value.trim().length} 字`;
  });

  $('resumeFile').addEventListener('change', async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    loading(true, [`正在解析 ${file.name}...`]);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const r = await fetch('/api/parse-resume', { method: 'POST', body: fd });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || '解析失败');
      $('resumeText').value = d.resume_text;
      $('resumeCount').textContent = `${d.char_count} 字`;
      $('resumeFileTag').textContent = `✓ ${d.filename}`;
      $('resumeFileTag').classList.remove('hidden');
      toast('简历已解析');
    } catch (err) { toast(err.message); }
    finally { loading(false); }
  });

  document.querySelectorAll('#jdSeg .seg-item').forEach((b) => {
    b.addEventListener('click', () => {
      S.jdMode = b.dataset.mode;
      document.querySelectorAll('#jdSeg .seg-item').forEach((x) => x.classList.toggle('active', x === b));
      $('jdSegThumb').style.transform = S.jdMode === 'image' ? 'translateX(100%)' : 'translateX(0)';
      $('jdTextPanel').classList.toggle('hidden', S.jdMode !== 'text');
      $('jdImagePanel').classList.toggle('hidden', S.jdMode !== 'image');
      $('jdFootHint').textContent = S.jdMode === 'image'
        ? '视觉模型提取 JD 截图后生成诊断'
        : '单次联合诊断，约 8~12 秒出稿';
    });
  });

  function setJdImg(file) {
    if (!file || !file.type.startsWith('image/')) return toast('请上传 JPG/PNG 图片');
    S.jdImageFile = file;
    const reader = new FileReader();
    reader.onload = (ev) => {
      $('jdPreviewImg').src = ev.target.result;
      $('jdPreviewImg').classList.remove('hidden');
      $('jdDropPrompt').classList.add('hidden');
    };
    reader.readAsDataURL(file);
  }
  $('jdImageFile').addEventListener('change', (e) => setJdImg(e.target.files[0]));
  const dz = $('jdDropzone');
  dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('dragover'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('dragover'));
  dz.addEventListener('drop', (e) => { e.preventDefault(); dz.classList.remove('dragover'); setJdImg(e.dataTransfer.files[0]); });

  async function fillSamplePreset() {
    const r = await fetch('/api/sample-preset');
    const d = await r.json();
    $('resumeText').value = d.resume_text;
    $('resumeCount').textContent = `${d.resume_text.length} 字`;
    document.querySelector('#jdSeg .seg-item[data-mode="text"]').click();
    $('jdText').value = d.jd_text;
  }

  $('btnSample').addEventListener('click', async () => {
    await fillSamplePreset();
    toast('已填入真实求职示例，点击下方按钮开始');
  });

  async function runDiagnoseFlow() {
    const rText = $('resumeText').value.trim();
    if (rText.length < 30) return toast('请先上传或粘贴简历内容');
    if (S.jdMode === 'text' && $('jdText').value.trim().length < 15) return toast('请输入目标 JD 文本或切换传截图');
    if (S.jdMode === 'image' && !S.jdImageFile) return toast('请先上传 JD 截图');

    S.originalResumeText = rText;
    try {
      if (S.jdMode === 'text') {
        // FAST SINGLE-CALL PATH (~50% faster!)
        loading(true, [
          '小真正在细读你的简历与岗位要求...',
          '正在寻找经历里最匹配的闪光点...',
          '正在为你整理第一版精炼初稿...',
        ], '已开启极速单次联合诊断 · 严守零编造红线');

        const res = await fetch('/api/analyze-fast', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            session_id: S.sessionId,
            resume_text: rText,
            jd_text: $('jdText').value.trim(),
          }),
        });
        const dJson = await res.json();
        if (!res.ok) throw new Error(dJson.error || '诊断失败');
        S.jdInfo = dJson.jd_info;
        S.diag = dJson;
      } else {
        // VLM IMAGE PATH
        loading(true, ['小真正在看懂你的 JD 截图...', '正在提取核心要求与关键词...'], '调用视觉模型过滤界面杂音');
        const fd = new FormData();
        fd.append('file', S.jdImageFile);
        fd.append('session_id', S.sessionId);
        const jdRes = await fetch('/api/parse-jd', { method: 'POST', body: fd });
        const jdJson = await jdRes.json();
        if (!jdRes.ok) throw new Error(jdJson.error || '截图识别失败');
        S.jdInfo = jdJson.jd_info;

        loading(true, ['已读懂目标岗位，正在诊断匹配度...', '正在生成整份精炼初稿...']);
        const dRes = await fetch('/api/diagnose-demo', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: S.sessionId, resume_text: rText, jd_info: S.jdInfo }),
        });
        const dJson = await dRes.json();
        if (!dRes.ok) throw new Error(dJson.error || '诊断生成失败');
        S.diag = dJson;
      }

      S.resumeHistory = [];
      S.editCount = 0;
      S.prepQuestions = null;
      S.maxStep = Math.max(S.maxStep, 3);

      renderWorkspace();
      switchCopilotTab('diag');
      goStep(2);
    } catch (err) { toast(err.message); }
    finally { loading(false); }
  }

  $('btnStart').addEventListener('click', runDiagnoseFlow);

  // ---------- Step 2: Workspace ----------
  function pushUndoSnapshot() {
    if (!S.diag?.demo_resume) return;
    S.resumeHistory.push(JSON.parse(JSON.stringify(S.diag.demo_resume)));
    if (S.resumeHistory.length > 15) S.resumeHistory.shift();
    $('btnUndo').disabled = S.resumeHistory.length === 0;
  }

  function renderWorkspace(flashIds = []) {
    const { jdInfo, diag } = S;
    $('diagRole').textContent = jdInfo.role_title;
    $('diagSummary').textContent = diag.overall_summary || '';

    const score = Math.max(0, Math.min(100, Number(diag.match_score) || 0));
    $('scoreArc').style.strokeDashoffset = 220 * (1 - score / 100);
    $('scoreVal').textContent = score;

    $('diagKeywords').innerHTML = (jdInfo.keywords || [])
      .slice(0, 6).map((k) => `<span class="ktag">${esc(k)}</span>`).join('');

    $('diagGaps').innerHTML = (diag.gaps || [])
      .slice(0, 3).map((g) => `<div class="gap-pill"><b>${esc(g.title)}：</b>${esc(g.detail)}</div>`).join('');

    const exps = (diag.demo_resume && diag.demo_resume.experiences) || [];
    $('diagExpList').innerHTML = exps.map((exp) => `
      <div class="mini-exp ${exp.recommended ? 'rec' : ''}" data-exp-id="${esc(exp.id)}">
        <div class="mini-exp-info">
          <div class="mini-exp-title">${esc(exp.title)}</div>
          <div class="mini-exp-sub">${exp._deepened ? '✓ 已深挖更新' : esc(exp.gap_hint || '点击开始 ≤3 轮追问')}</div>
        </div>
        <span class="mini-exp-go">${exp._deepened ? '再挖' : (exp.recommended ? '推荐深挖' : '深挖')}</span>
      </div>
    `).join('');

    document.querySelectorAll('.mini-exp').forEach((card) => {
      card.addEventListener('click', () => startDeepDive(card.dataset.expId));
    });

    renderResumeCanvas(flashIds);
  }

  function renderResumeCanvas(flashIds = []) {
    const r = S.diag?.demo_resume || {};
    const interns = (r.experiences || []).filter((e) => (e.category || '').includes('实习'));
    const projs = (r.experiences || []).filter((e) => !(e.category || '').includes('实习'));
    const flashSet = new Set(flashIds);

    const renderExp = (list) => list.map((exp) => `
      <div class="rp-block ${flashSet.has(exp.id) ? 'flash-updated' : ''}" data-block-id="${esc(exp.id)}">
        <div class="rp-block-tools no-print">
          <button class="mini-tool" data-act="deep" data-id="${esc(exp.id)}" type="button">✨ 深挖</button>
          <button class="mini-tool" data-act="chat" data-title="${esc(exp.title)}" type="button">💬 微调</button>
        </div>
        <div class="rp-exp-head">
          <span>${esc(exp.title)}</span>
          <span>${esc(exp.period || '')}</span>
        </div>
        ${(exp.bullets || []).map((b) => `<div class="rp-line"><strong>${esc(b.label)}：</strong>${esc(b.text)}</div>`).join('')}
      </div>
    `).join('');

    $('resumeCanvas').innerHTML = `
      <div class="rp-head">
        <div class="rp-top">
          <div class="rp-name">${esc(r.name || '候选人')}</div>
          <div class="rp-intent">求职意向：${esc(r.target_role || S.jdInfo?.role_title || '')}</div>
        </div>
        <div class="rp-contact">${esc(r.contact || '')}</div>
      </div>

      ${(r.education && r.education.length) ? `
        <div class="rp-sec">教育背景</div>
        <div class="rp-block ${flashSet.has('education') ? 'flash-updated' : ''}">
          <div class="rp-block-tools no-print">
            <button class="mini-tool" data-act="chat" data-title="教育背景" type="button">💬 微调</button>
          </div>
          ${r.education.map((ed) => `<div class="rp-line">${esc(ed)}</div>`).join('')}
        </div>
      ` : ''}

      ${interns.length ? `<div class="rp-sec">实习经历</div>${renderExp(interns)}` : ''}
      ${projs.length ? `<div class="rp-sec">项目经历</div>${renderExp(projs)}` : ''}

      ${(r.honors_and_research && r.honors_and_research.length) ? `
        <div class="rp-sec">科研与荣誉</div>
        <div class="rp-block ${flashSet.has('honors') || flashSet.has('honors_and_research') ? 'flash-updated' : ''}">
          <div class="rp-block-tools no-print">
            <button class="mini-tool" data-act="chat" data-title="科研与荣誉" type="button">💬 微调</button>
          </div>
          ${r.honors_and_research.map((h) => `<div class="rp-line">• ${esc(h)}</div>`).join('')}
        </div>
      ` : ''}

      ${(r.skills && r.skills.length) ? `
        <div class="rp-sec">个人技能</div>
        <div class="rp-block ${flashSet.has('skills') ? 'flash-updated' : ''}">
          <div class="rp-block-tools no-print">
            <button class="mini-tool" data-act="chat" data-title="个人技能" type="button">💬 微调</button>
          </div>
          ${r.skills.map((s) => `<div class="rp-line"><strong>${esc(s.label)}：</strong>${esc(s.text)}</div>`).join('')}
        </div>
      ` : ''}
    `;

    $('resumeCanvas').querySelectorAll('.mini-tool').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        e.stopPropagation();
        if (btn.dataset.act === 'deep') {
          startDeepDive(btn.dataset.id);
        } else {
          switchCopilotTab('chat');
          const inp = $('chatEditInput');
          inp.value = `针对「${btn.dataset.title}」这部分，帮我`;
          inp.focus();
        }
      });
    });

    $('btnUndo').disabled = S.resumeHistory.length === 0;
    $('canvasStatus').textContent = S.editCount > 0
      ? `实时预览 · 已精修 ${S.editCount} 次`
      : '实时预览 · 悬停右侧任意模块可深挖或微调';
  }

  $('btnUndo').addEventListener('click', () => {
    if (!S.resumeHistory.length) return;
    S.diag.demo_resume = S.resumeHistory.pop();
    S.editCount = Math.max(0, S.editCount - 1);
    renderWorkspace();
    toast('已撤销上一步修改');
  });

  $('btnCopyResume').addEventListener('click', () => {
    const txt = $('resumeCanvas').innerText;
    navigator.clipboard.writeText(txt).then(() => {
      telemetry('copy_demo', { char_count: txt.length });
      toast('已复制整份简历文本');
    });
  });

  $('btnPrintPdf').addEventListener('click', () => {
    telemetry('export_pdf', { role: S.jdInfo?.role_title });
    window.print();
  });

  $('btnToInterview').addEventListener('click', () => loadInterviewPrep());

  // ---------- Tab B: Deep-Dive ----------
  $('btnGoPickExp').addEventListener('click', () => switchCopilotTab('diag'));
  $('btnToggleWl').addEventListener('click', () => $('wlDrawer').classList.toggle('hidden'));

  function getActiveExp() {
    return (S.diag?.demo_resume?.experiences || []).find((x) => x.id === S.activeExpId);
  }

  async function startDeepDive(expId) {
    S.activeExpId = expId;
    const exp = getActiveExp();
    if (!exp) return;

    S.deep = { history: [], extracted_facts: [], skipped_dimensions: [], turn: 0, max_turns: 3, status: 'idle', quick_hints: [] };
    S.deepRewrite = null;

    $('deepEmpty').classList.add('hidden');
    $('deepActive').classList.remove('hidden');
    $('deepResultBox').classList.add('hidden');
    $('deepStream').classList.remove('hidden');
    $('deepExpName').textContent = exp.title;
    switchCopilotTab('deep');
    await runDeepStep(null, false);
  }

  function appendTypingRow(container, text) {
    const row = document.createElement('div');
    row.className = 'ai-row typing-row';
    row.innerHTML = `
      <img class="chat-avatar" src="/static/assets/mascot.svg" alt="小真" />
      <div class="bubble bubble-ai bubble-typing">
        <span>${esc(text)}</span>
        <span class="typing-dots"><i></i><i></i><i></i></span>
      </div>`;
    container.appendChild(row);
    container.scrollTop = container.scrollHeight;
    return row;
  }

  async function runDeepStep(reply, skip) {
    const exp = getActiveExp();
    const stream = $('deepStream');
    if (reply) {
      stream.insertAdjacentHTML('beforeend', `<div class="bubble bubble-user">${esc(reply)}</div>`);
    } else if (skip) {
      stream.insertAdjacentHTML('beforeend', `<div class="bubble bubble-skip">【跳过此维度】</div>`);
    }
    const typingRow = appendTypingRow(stream, skip ? '记下已跳过，准备下一问' : '小真思考追问中');
    $('btnDeepSend').disabled = true;
    $('btnDeepSkip').disabled = true;
    try {
      const r = await fetch('/api/interview/step', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: S.sessionId,
          experience: exp,
          jd_info: S.jdInfo,
          history: S.deep.history,
          skipped_dimensions: S.deep.skipped_dimensions,
          extracted_facts: S.deep.extracted_facts,
          user_reply: reply,
          skip_current: skip,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || '追问失败');
      S.deep = { ...d, quick_hints: d.quick_hints || [] };
      renderDeepPane();
    } catch (err) {
      typingRow.remove();
      toast(err.message);
    } finally {
      $('btnDeepSend').disabled = false;
      $('btnDeepSkip').disabled = false;
    }
  }

  function renderDeepPane() {
    const d = S.deep;
    const dots = $('turnDots').querySelectorAll('.tdot');
    dots.forEach((dot, i) => dot.classList.toggle('on', i < d.turn));
    $('turnTxt').textContent = d.status === 'done' ? '收集完成' : `第 ${d.turn}/${d.max_turns} 轮`;

    const exp = getActiveExp();
    const wlLines = [`[原简历] ${exp?.original_text || ''}`];
    (d.extracted_facts || []).forEach((f) => wlLines.push(`[第${f.turn}轮] ${f.fact}`));
    if ((d.skipped_dimensions || []).length) wlLines.push(`[禁编造] ${d.skipped_dimensions.join('、')}`);
    $('wlContent').textContent = wlLines.join('\n');

    const stream = $('deepStream');
    stream.innerHTML = (d.history || []).map((m) => {
      if (m.role === 'assistant') {
        return `
          <div class="ai-row">
            <img class="chat-avatar" src="/static/assets/mascot.svg" alt="小真" />
            <div class="bubble bubble-ai"><div class="bubble-tag">${esc(m.dimension || '追问')}</div>${esc(m.content)}</div>
          </div>`;
      }
      return `<div class="bubble ${m.skipped ? 'bubble-skip' : 'bubble-user'}">${esc(m.content)}</div>`;
    }).join('');
    stream.scrollTop = stream.scrollHeight;

    $('deepHints').innerHTML = (d.quick_hints || [])
      .map((h) => `<button class="qchip btn-tactile" type="button">${esc(h)}</button>`).join('');
    $('deepHints').querySelectorAll('.qchip').forEach((c) => {
      c.addEventListener('click', () => {
        const inp = $('deepInput');
        inp.value = inp.value ? `${inp.value}；${c.textContent}` : c.textContent;
        inp.focus();
      });
    });

    const isDone = d.status === 'done';
    $('deepInputArea').classList.toggle('hidden', isDone);
    $('deepReadyBar').classList.toggle('hidden', !isDone);
  }

  $('btnDeepSend').addEventListener('click', () => {
    const val = $('deepInput').value.trim();
    if (!val) return toast('输入真实细节，或点「跳过」');
    $('deepInput').value = '';
    runDeepStep(val, false);
  });
  $('deepInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('btnDeepSend').click(); }
  });
  $('btnDeepSkip').addEventListener('click', () => { $('deepInput').value = ''; runDeepStep(null, true); });

  $('btnGenDeepRewrite').addEventListener('click', async () => {
    const exp = getActiveExp();
    const btn = $('btnGenDeepRewrite');
    const typingRow = appendTypingRow($('deepStream'), '正在基于白名单精炼改写并核查');
    btn.disabled = true;
    try {
      const r = await fetch('/api/rewrite', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: S.sessionId,
          experience: exp,
          jd_info: S.jdInfo,
          extracted_facts: S.deep.extracted_facts,
          skipped_dimensions: S.deep.skipped_dimensions,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || '改写失败');
      S.deepRewrite = d;
      S.allExtractedFacts.push(...(S.deep.extracted_facts || []));
      typingRow.remove();
      renderDeepRewrite();
    } catch (err) {
      typingRow.remove();
      toast(err.message);
    } finally {
      btn.disabled = false;
    }
  });

  function renderDeepRewrite() {
    const d = S.deepRewrite;
    const gs = d.guardrail_summary || {};
    $('deepStream').classList.add('hidden');
    $('deepReadyBar').classList.add('hidden');
    $('deepResultBox').classList.remove('hidden');

    const badge = $('drGuardBadge');
    badge.className = gs.total_flags === 0 ? 'pill-ok' : 'pill-warn';
    badge.textContent = gs.total_flags === 0 ? '✓ 独立核查：0 幻觉风险' : `⚠ 检出 ${gs.total_flags} 处待确认`;

    $('drBullets').innerHTML = (d.rewritten_bullets || []).map((b, i) => `
      <div class="dr-card ${(b.risk_flags || []).length ? 'flagged' : ''}">
        <div><strong>${esc(b.label)}：</strong>${esc(b.text)}</div>
        <div class="dr-src">
          ${(b.sources || []).map((s) => `<span class="src-tag">来源：${esc(s)}</span>`).join('')}
        </div>
        ${(b.risk_flags || []).map((fl, j) => `
          <div class="flag-line" id="dfl-${i}-${j}">
            <span>⚠ ${esc(fl.phrase)}（${esc(fl.reason)}）</span>
            <button class="flag-ok-btn" data-el="dfl-${i}-${j}" type="button">属实</button>
          </div>
        `).join('')}
      </div>
    `).join('');

    $('drBullets').querySelectorAll('.flag-ok-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const line = $(btn.dataset.el);
        line.style.background = 'var(--ok-soft)';
        line.style.color = 'var(--ok)';
        line.innerHTML = '<span>✓ 已确认属实</span>';
        telemetry('fact_flag_action', { action: 'confirm' });
      });
    });
  }

  $('btnApplyDeep').addEventListener('click', () => {
    const exp = getActiveExp();
    if (!exp || !S.deepRewrite) return;
    pushUndoSnapshot();
    exp.bullets = S.deepRewrite.rewritten_bullets.map((b) => ({ label: b.label, text: b.text }));
    exp._deepened = true;
    S.editCount += 1;
    S.prepQuestions = null;
    telemetry('copy_rewrite', { action: 'apply_deep', exp_id: exp.id });
    renderWorkspace([exp.id]);
    toast('已实时更新到右侧简历');
  });

  // ---------- Tab C: Free Conversational Editor (Non-Blocking + Fast Patch!) ----------
  async function runChatEdit(instruction) {
    const clean = (instruction || '').trim();
    if (!clean) return;
    const stream = $('chatEditStream');
    stream.insertAdjacentHTML('beforeend', `<div class="bubble bubble-user">${esc(clean)}</div>`);
    const typingRow = appendTypingRow(stream, '小真正在局部精修对应段落');
    $('btnChatEditSend').disabled = true;

    try {
      const r = await fetch('/api/chat-edit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: S.sessionId,
          current_resume: S.diag.demo_resume,
          original_resume_text: S.originalResumeText,
          jd_info: S.jdInfo,
          extra_facts: S.allExtractedFacts,
          instruction: clean,
          chat_history: S.chatEditHistory,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || '修改失败');

      pushUndoSnapshot();
      S.diag.demo_resume = d.updated_resume;
      S.editCount += 1;
      S.prepQuestions = null;
      S.chatEditHistory.push({ role: 'user', content: clean }, { role: 'assistant', content: d.reply });

      const warnHtml = (d.risk_flags || []).length
        ? `<div class="bubble-warn">⚠ 核查提醒：${d.risk_flags.map((f) => esc(f.reason)).join('；')}</div>`
        : '';
      typingRow.querySelector('.bubble').className = 'bubble bubble-ai';
      typingRow.querySelector('.bubble').innerHTML = `✓ ${esc(d.reply)}${warnHtml}`;
      stream.scrollTop = stream.scrollHeight;

      renderWorkspace(d.changed_ids || []);
      toast('右侧简历已更新，可点「撤销」回退');
    } catch (err) {
      typingRow.remove();
      stream.insertAdjacentHTML('beforeend', `<div class="bubble bubble-skip">修改失败：${esc(err.message)}</div>`);
      toast(err.message);
    } finally {
      $('btnChatEditSend').disabled = false;
    }
  }

  $('btnChatEditSend').addEventListener('click', () => {
    const inp = $('chatEditInput');
    const val = inp.value.trim();
    if (!val) return toast('请输入修改要求');
    inp.value = '';
    runChatEdit(val);
  });
  $('chatEditInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('btnChatEditSend').click(); }
  });
  document.querySelectorAll('#chatQuickPrompts .qchip').forEach((btn) => {
    btn.addEventListener('click', () => runChatEdit(btn.dataset.prompt));
  });

  // ---------- Step 3: Interview Prep + Sample Answers ----------
  async function loadInterviewPrep(force = false) {
    if (S.prepQuestions && !force) {
      renderPrepCards();
      goStep(3);
      return;
    }
    loading(true, [
      '小真正在模拟一线面试官视角...',
      '正在为你定制高频追问与口语化高分示范...',
    ], '回答示例完全基于你的真实简历，方便直接内化表达');
    try {
      const r = await fetch('/api/interview-prep', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: S.sessionId,
          final_resume: S.diag.demo_resume,
          jd_info: S.jdInfo,
        }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.error || '生成面试题失败');
      S.prepQuestions = d.questions || [];
      renderPrepCards();
      goStep(3);
    } catch (err) { toast(err.message); }
    finally { loading(false); }
  }

  function renderPrepCards() {
    $('prepCards').innerHTML = (S.prepQuestions || []).map((q, i) => `
      <div class="acc-card ${i === 0 ? 'open' : ''}">
        <button class="acc-trigger" type="button">
          <div class="acc-left">
            <span class="acc-tag">${esc(q.tag || '高频追问')}</span>
            <span class="acc-q">Q${i + 1}. ${esc(q.question)}</span>
          </div>
          <span class="acc-chevron">▾</span>
        </button>
        <div class="acc-body">
          <div class="acc-inner">
            <div class="acc-content">
              <div class="acc-row-item">
                <div class="acc-row-label">🎯 考察意图</div>
                <div>${esc(q.intent)}</div>
              </div>
              <div class="acc-row-item">
                <div class="acc-row-label">🧭 答题锚点</div>
                <div>${esc(q.anchor)}</div>
              </div>
              <div class="acc-sample">
                <div class="acc-sample-head">
                  <span class="acc-sample-label">💬 高分回答示例（基于你的真实经历）</span>
                  <div class="acc-sample-btns">
                    <button class="btn-ask-this btn-tactile" data-qidx="${i}" type="button">💬 问小真这题</button>
                    <button class="btn-copy-ans btn-tactile" data-idx="${i}" type="button">复制话术</button>
                  </div>
                </div>
                <p class="acc-sample-text">${esc(q.sample_answer || '（暂无回答示例，点右上角「重新押题」即可生成）')}</p>
              </div>
            </div>
          </div>
        </div>
      </div>
    `).join('');

    $('prepCards').querySelectorAll('.acc-trigger').forEach((tr) => {
      tr.addEventListener('click', () => tr.closest('.acc-card').classList.toggle('open'));
    });
    $('prepCards').querySelectorAll('.btn-copy-ans').forEach((btn) => {
      btn.addEventListener('click', () => {
        const q = S.prepQuestions[Number(btn.dataset.idx)];
        if (q?.sample_answer) {
          navigator.clipboard.writeText(q.sample_answer).then(() => toast('已复制参考回答话术'));
        }
      });
    });
    $('prepCards').querySelectorAll('.btn-ask-this').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = Number(btn.dataset.qidx);
        const inp = $('prepChatInput');
        inp.value = `针对第 ${i + 1} 题，`;
        inp.focus();
      });
    });
  }

  async function sendPrepChat(msg) {
    const clean = (msg || '').trim();
    if (!clean) return;
    const stream = $('prepChatStream');
    stream.insertAdjacentHTML('beforeend', `<div class="bubble bubble-user">${esc(clean)}</div>`);
    const typingRow = appendTypingRow(stream, '小真正在组织回答');
    const bubble = typingRow.querySelector('.bubble');
    $('btnPrepChatSend').disabled = true;

    let fullText = '';
    try {
      const resp = await fetch('/api/interview-chat-stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: S.sessionId,
          final_resume: S.diag?.demo_resume || {},
          jd_info: S.jdInfo || {},
          questions: S.prepQuestions || [],
          history: S.prepChatHistory,
          message: clean,
        }),
      });
      if (!resp.ok || !resp.body) throw new Error('流式连接失败');

      const reader = resp.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';
      bubble.className = 'bubble bubble-ai';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split('\n\n');
        buf = parts.pop() || '';
        for (const part of parts) {
          const line = part.trim();
          if (!line.startsWith('data:')) continue;
          const payload = line.slice(5).trim();
          if (payload === '[DONE]') continue;
          try {
            const obj = JSON.parse(payload);
            if (obj.error) throw new Error(obj.error);
            if (obj.delta) {
              fullText += obj.delta;
              bubble.innerHTML = esc(fullText).replace(/\n/g, '<br/>') + '<span class="stream-cursor"></span>';
              stream.scrollTop = stream.scrollHeight;
            }
          } catch (pe) {
            if (pe.message && !pe.message.includes('JSON')) throw pe;
          }
        }
      }
      bubble.innerHTML = esc(fullText || '（暂无回复）').replace(/\n/g, '<br/>');
      S.prepChatHistory.push({ role: 'user', content: clean }, { role: 'assistant', content: fullText });
    } catch (err) {
      typingRow.remove();
      stream.insertAdjacentHTML('beforeend', `<div class="bubble bubble-skip">回复失败：${esc(err.message)}</div>`);
      toast(err.message);
    } finally {
      $('btnPrepChatSend').disabled = false;
    }
  }

  $('btnPrepChatSend').addEventListener('click', () => {
    const inp = $('prepChatInput');
    const val = inp.value.trim();
    if (!val) return toast('请输入你想问的面试问题');
    inp.value = '';
    sendPrepChat(val);
  });
  $('prepChatInput').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('btnPrepChatSend').click(); }
  });
  document.querySelectorAll('#prepQuickChips .qchip').forEach((btn) => {
    btn.addEventListener('click', () => sendPrepChat(btn.dataset.q));
  });

  $('btnBackWorkspace').addEventListener('click', () => goStep(2));
  $('btnRegenPrep').addEventListener('click', () => loadInterviewPrep(true));

  // ---------- Feedback Modal ----------
  let fbRating = 5;
  const fbTags = new Set();
  $('btnFeedback').addEventListener('click', () => $('feedbackModal').classList.remove('hidden'));
  $('btnCloseFeedback').addEventListener('click', () => $('feedbackModal').classList.add('hidden'));
  $('feedbackModal').addEventListener('click', (e) => { if (e.target === $('feedbackModal')) $('feedbackModal').classList.add('hidden'); });

  document.querySelectorAll('#ratingRow .rate-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      fbRating = Number(btn.dataset.val);
      document.querySelectorAll('#ratingRow .rate-btn').forEach((b) => b.classList.toggle('active', b === btn));
    });
  });
  document.querySelectorAll('#fbTagRow .fb-tag').forEach((btn) => {
    btn.addEventListener('click', () => {
      const t = btn.dataset.tag;
      if (fbTags.has(t)) { fbTags.delete(t); btn.classList.remove('selected'); }
      else { fbTags.add(t); btn.classList.add('selected'); }
    });
  });
  $('btnSubmitFeedback').addEventListener('click', async () => {
    const comment = $('fbComment').value.trim();
    try {
      const r = await fetch('/api/feedback', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session_id: S.sessionId,
          rating: fbRating,
          tags: Array.from(fbTags),
          comment,
        }),
      });
      if (!r.ok) throw new Error('提交失败');
      $('fbComment').value = '';
      fbTags.clear();
      document.querySelectorAll('#fbTagRow .fb-tag').forEach((b) => b.classList.remove('selected'));
      $('feedbackModal').classList.add('hidden');
      toast('感谢反馈！已记录到内测数据看板 🧡');
    } catch (err) { toast(err.message); }
  });

  // ---------- Metrics Modal ----------
  $('btnMetrics').addEventListener('click', async () => {
    $('metricsModal').classList.remove('hidden');
    const r = await fetch('/api/metrics');
    const d = await r.json();
    const m = d.metrics || {};
    const tiles = [
      ['会话数', m.total_sessions || 0],
      ['采纳率', `${m.adoption_rate || 0}%`],
      ['跳过防编造', m.skips || 0],
      ['核查拦截', m.flags_triggered || 0],
      ['反馈条数', m.feedback_count || 0],
      ['平均满意度', m.avg_rating ? `${m.avg_rating}/5` : '—'],
    ];
    $('metricsGrid').innerHTML = tiles.map(([l, v]) => `<div class="m-tile"><div class="m-num">${v}</div><div class="m-lbl">${l}</div></div>`).join('');
    const fbBox = $('metricsFeedbacks');
    const fbs = m.recent_feedbacks || [];
    if (fbs.length) {
      fbBox.classList.remove('hidden');
      fbBox.innerHTML = '<div class="fb-recent-title">最近反馈</div>' + fbs.map((f) =>
        `<div class="fb-item"><strong>${f.rating || '-'}★</strong> ${(f.tags || []).map((t) => `[${esc(t)}]`).join(' ')} ${esc(f.comment || '（仅评分）')}</div>`
      ).join('');
    } else {
      fbBox.classList.add('hidden');
    }
  });
  $('btnCloseMetrics').addEventListener('click', () => $('metricsModal').classList.add('hidden'));
  $('metricsModal').addEventListener('click', (e) => { if (e.target === $('metricsModal')) $('metricsModal').classList.add('hidden'); });

  bindMicroUX();
})();
