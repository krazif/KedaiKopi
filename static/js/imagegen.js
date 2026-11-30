// KedaiKopi — imagegen.js
// Scene generation modal, ComfyUI integration, image gallery.

let lastGenSceneClientId = null; // track last inserted image msg for regenerate
let genSceneHistory = []; // {image_path, seed, prompt} entries
let lastPreviewedImage = null; // {filename, prompt, seed} — currently previewed image for Insert to Chat

function openGenerateSceneModal() {
  lastGenSceneClientId = null;
  genSceneHistory = [];
  const overlay = document.getElementById('genSceneOverlay');
  overlay.style.display = 'flex';
  document.getElementById('genSceneStatus').textContent = '';
  document.getElementById('genScenePreviewWrap').style.display = 'none';
  document.getElementById('genSceneHistoryWrap').style.display = 'none';
  document.getElementById('genSceneHistory').innerHTML = '';
  document.getElementById('genSceneBtn').disabled = false;
  document.getElementById('genSceneBtn').textContent = 'Generate';
  document.getElementById('genSceneRegenBtn').style.display = 'none';
  document.getElementById('genSceneInsertBtn').style.display = 'none';
  document.getElementById('genSceneBgBtn').style.display = 'none';
  // Reset seed: if Auto is on, clear the field (random each time); otherwise roll a seed
  if (document.getElementById('genSceneAutoSeed').checked) {
    document.getElementById('genSceneSeed').value = '';
  } else {
    rollGenSceneSeed();
  }
  checkComfyUIStatus();
  const povSel = document.getElementById('genScenePov');
  if (povSel) povSel.value = (typeof rpImagePov !== 'undefined' && rpImagePov) ? rpImagePov : 'auto';
  const tokSel = document.getElementById('genSceneTokens');
  if (tokSel) tokSel.value = (typeof rpImageTokenCap !== 'undefined' && rpImageTokenCap) ? rpImageTokenCap : '512';
  const styleSel = document.getElementById('genSceneStyle');
  if (styleSel) styleSel.value = (typeof rpImagePromptStyle !== 'undefined' && rpImagePromptStyle) ? rpImagePromptStyle : 'prose';
  // no auto-prefill (Razif): opening the window must not spend an LLM
  // call — the ✨ Autogen button is there when he wants a caption.
  loadWorkflowChoices();
  loadFaceModelChoices();
  loadAspectChoices();
  galleryShowAll = false;   // reopening: back to the this-session default
  loadImageGallery();
}

async function loadWorkflowChoices() {
  // saved presets from Settings → same /api/workflows source
  const sel = document.getElementById('genSceneWorkflow');
  if (!sel) return;
  const keep = sel.value;
  try {
    const res = await fetch('/api/workflows');
    const presets = await res.json();
    sel.innerHTML = '<option value="">⚙ Default (settings)</option>';
    Object.keys(presets || {}).sort().forEach(name => {
      const o = document.createElement('option');
      o.value = name;
      o.textContent = name;
      sel.appendChild(o);
    });
    if ([...sel.options].some(o => o.value === keep)) sel.value = keep;
  } catch (e) {
    // keep whatever is there — Default at minimum
  }
}

async function loadFaceModelChoices() {
  // live from ComfyUI via the combo proxy — folder-backed list, always current
  const sel = document.getElementById('genSceneFace');
  if (!sel) return;
  const keep = sel.value;
  try {
    const res = await fetch('/api/imagegen/combo?class=ReActorLoadFaceModel&field=face_model');
    const data = await res.json();
    const values = (data && data.success && data.values) || [];
    sel.innerHTML = '<option value="">⚙ Workflow default</option>';
    values.forEach(v => {
      const o = document.createElement('option');
      o.value = v;
      o.textContent = v;
      sel.appendChild(o);
    });
    if ([...sel.options].some(o => o.value === keep)) sel.value = keep;
  } catch (e) {
    // ComfyUI unreachable — leave the single default option
  }
}

async function loadAspectChoices() {
  // live from ComfyUI via the combo proxy so the list always matches the
  // installed Resolution Selector pack; on failure the markup's options stay
  const sel = document.getElementById('genSceneAspect');
  if (!sel) return;
  const keep = sel.value;
  try {
    const res = await fetch('/api/imagegen/combo?class=ResolutionSelector&field=aspect_ratio');
    const data = await res.json();
    const values = (data && data.success && data.values) || [];
    if (!values.length) return;
    sel.innerHTML = '<option value="">⚙ Workflow default</option>';
    values.forEach(v => {
      const o = document.createElement('option');
      o.value = v;
      o.textContent = v;
      sel.appendChild(o);
    });
    if ([...sel.options].some(o => o.value === keep)) sel.value = keep;
  } catch (e) {
    // ComfyUI unreachable — keep the built-in options
  }
}

function rollGenSceneSeed() {
  document.getElementById('genSceneSeed').value = Math.floor(Math.random() * 4294967296);
}

function onGenSceneAutoSeedChange() {
  const auto = document.getElementById('genSceneAutoSeed').checked;
  const seedInput = document.getElementById('genSceneSeed');
  const diceBtn = document.getElementById('genSceneDiceBtn');
  if (auto) {
    seedInput.value = '';
    seedInput.placeholder = 'random';
    diceBtn.style.opacity = '0.5';
  } else {
    rollGenSceneSeed();
    seedInput.placeholder = '0';
    diceBtn.style.opacity = '1';
  }
}

function getGenSceneSeedPayload() {
  const auto = document.getElementById('genSceneAutoSeed').checked;
  if (auto) return {};
  const v = parseInt(document.getElementById('genSceneSeed').value);
  if (isNaN(v)) return {};
  return { seed: v };
}

function showGenSceneSeed(seed) {
  if (seed !== undefined && seed !== null) {
    const statusEl = document.getElementById('genSceneStatus');
    const cur = statusEl.textContent.replace(/\s*\(seed:.*\)/, '');
    statusEl.textContent = cur + '  (seed: ' + seed + ')';
    // Also update the seed input so user sees what was used
    if (!document.getElementById('genSceneAutoSeed').checked) {
      document.getElementById('genSceneSeed').value = seed;
    }
  }
}

// ── Resolution: aspect ratio + megapixels, the Resolution Selector node's
// own inputs. Unset fields are omitted — the workflow's saved values stay. ──
function getGenSceneResolution() {
  const payload = {};
  const aspect = (document.getElementById('genSceneAspect') || {}).value || '';
  if (aspect) payload.aspect_ratio = aspect;
  const mp = parseFloat((document.getElementById('genSceneMegapixels') || {}).value);
  if (!isNaN(mp) && mp > 0) payload.megapixels = mp;
  return payload;
}

// ── ComfyUI status check ──
async function checkComfyUIStatus() {
  const dot = document.getElementById('genSceneStatusDot');
  if (!dot) return;
  dot.style.background = '#999';
  dot.title = 'Checking ComfyUI...';
  try {
    const r = await fetch('/api/imagegen/status');
    // a plain-text 500 ("Internal Server Error") must not die on JSON.parse
    const j = await r.json().catch(() => ({ success: false, error: 'Server error (HTTP ' + r.status + ')' }));
    if (j.enabled && j.reachable) {
      dot.style.background = '#4ade80';
      dot.title = 'ComfyUI connected ✓';
    } else if (j.enabled && !j.reachable) {
      dot.style.background = '#f87171';
      dot.title = 'ComfyUI not reachable ✗';
    } else {
      dot.style.background = '#facc15';
      dot.title = 'Image generation disabled in settings';
    }
  } catch {
    dot.style.background = '#f87171';
    dot.title = 'Cannot reach server';
  }
}

// ── Generation history ──
function pushGenSceneHistory(imagePath, seed, promptText) {
  genSceneHistory.push({ image_path: imagePath, seed, prompt: promptText });
  renderGenSceneHistory();
}

function renderGenSceneHistory() {
  const wrap = document.getElementById('genSceneHistoryWrap');
  const container = document.getElementById('genSceneHistory');
  if (!wrap || !container) return;
  if (genSceneHistory.length === 0) {
    wrap.style.display = 'none';
    return;
  }
  wrap.style.display = 'block';
  const apiBase = '/api/rp/images/';
  container.innerHTML = '';
  genSceneHistory.forEach((entry, i) => {
    const thumb = document.createElement('div');
    thumb.style.cssText = 'flex-shrink:0;cursor:pointer;text-align:center';
    const img = document.createElement('img');
    img.src = apiBase + encodeURIComponent(entry.image_path);
    img.style.cssText = 'width:64px;height:64px;object-fit:cover;border-radius:4px;border:1px solid var(--border)';
    img.title = entry.prompt || '';
    const label = document.createElement('div');
    label.style.cssText = 'font-size:10px;color:var(--text-dim);font-family:monospace;margin-top:2px';
    label.textContent = entry.seed !== undefined && entry.seed !== null ? String(entry.seed).slice(-6) : '?';
    thumb.appendChild(img);
    thumb.appendChild(label);
    thumb.onclick = () => {
      // Fill seed from this entry
      document.getElementById('genSceneAutoSeed').checked = false;
      onGenSceneAutoSeedChange();
      document.getElementById('genSceneSeed').value = entry.seed || 0;
      // Also fill prompt
      if (entry.prompt) document.getElementById('genScenePrompt').value = entry.prompt;
      openFullSizePreview(apiBase + encodeURIComponent(entry.image_path), entry.image_path);
    };
    container.appendChild(thumb);
  });
}

function closeGenSceneModal() {
  document.getElementById('genSceneOverlay').style.display = 'none';
}

// ── Image gallery (all uploads, grouped by date) ──
let galleryImages = [];
let galleryPage = 0;
const GALLERY_PAGE_SIZE = 50;

let galleryShowAll = false;     // "Show all" toggle — defaults to this-session scope
let galleryStarredOnly = false; // "⭐ Starred" toggle — favourites only

function toggleGalleryStarred() {
  galleryStarredOnly = !galleryStarredOnly;
  loadImageGallery();
}

function toggleGalleryScope() {
  // without a session everything is showing already — the click just
  // reloads that view instead of flipping to a meaningless state
  const inSession = (typeof rpActiveSessionId !== 'undefined' && rpActiveSessionId);
  galleryShowAll = inSession ? !galleryShowAll : false;
  loadImageGallery();
}

async function loadImageGallery() {
  const container = document.getElementById('genSceneGallery');
  if (!container) return;
  container.innerHTML = '<div style="text-align:center;color:var(--text-dim);font-size:12px;padding:20px">Loading...</div>';
  try {
    // gallery scoping: a session is open → only its images (unless
    // "Show all" is on); none selected → everything
    const inSession = (typeof rpActiveSessionId !== 'undefined' && rpActiveSessionId);
    const params = new URLSearchParams();
    if (inSession && !galleryShowAll) params.set('session_id', rpActiveSessionId);
    if (galleryStarredOnly) params.set('starred', '1');
    const qs = params.toString();
    const resp = await fetch('/api/images' + (qs ? '?' + qs : ''));
    const data = await resp.json();
    galleryImages = data.images || [];
    galleryPage = 0;
    renderImageGallery();
  } catch (e) {
    container.innerHTML = '<div style="text-align:center;color:#f87171;font-size:12px;padding:20px">Failed to load gallery</div>';
  }
}

function renderImageGallery() {
  const container = document.getElementById('genSceneGallery');
  const countEl = document.getElementById('genSceneGalleryCount');
  if (!container) return;
  const apiBase = '/api/rp/images/';

  if (galleryImages.length === 0) {
    container.innerHTML = '<div style="text-align:center;color:var(--text-dim);font-size:12px;padding:20px">No images uploaded yet</div>';
    if (countEl) countEl.textContent = '';
    return;
  }

  const totalPages = Math.ceil(galleryImages.length / GALLERY_PAGE_SIZE);
  if (galleryPage >= totalPages) galleryPage = totalPages - 1;
  if (galleryPage < 0) galleryPage = 0;

  const inSession = (typeof rpActiveSessionId !== 'undefined' && rpActiveSessionId);
  const scoped = inSession && !galleryShowAll;
  const scope = scoped ? 'this session' : 'all sessions';
  if (countEl) countEl.textContent = `${galleryImages.length} image${galleryImages.length > 1 ? 's' : ''} · ${scope}`;
  const scopeBtn = document.getElementById('genSceneGalleryScopeBtn');
  if (scopeBtn) {
    // always shown (Razif) — label flips only while a session scope is on
    scopeBtn.textContent = (inSession && galleryShowAll) ? 'This session' : 'Show all';
  }
  const starBtn = document.getElementById('genSceneGalleryStarBtn');
  if (starBtn) {
    starBtn.style.fontWeight = galleryStarredOnly ? 'bold' : '';
    starBtn.style.color = galleryStarredOnly ? '#f5c542' : '';
    starBtn.title = galleryStarredOnly ? 'Showing starred favourites only — click to show all' : 'Show only starred favourites';
  }

  // Slice current page
  const startIdx = galleryPage * GALLERY_PAGE_SIZE;
  const pageImages = galleryImages.slice(startIdx, startIdx + GALLERY_PAGE_SIZE);

  // Group by date
  const groups = {};
  pageImages.forEach(img => {
    const d = img.date || 'Unknown';
    if (!groups[d]) groups[d] = [];
    groups[d].push(img);
  });

  container.innerHTML = '';
  const sortedDates = Object.keys(groups).sort((a, b) => b.localeCompare(a));
  sortedDates.forEach(date => {
    const dateHeader = document.createElement('div');
    dateHeader.style.cssText = 'font-size:11px;font-weight:bold;color:var(--text-dim);margin:8px 0 4px 0;position:sticky;top:0;background:var(--bg);padding:2px 0';
    dateHeader.textContent = date;
    container.appendChild(dateHeader);

    const row = document.createElement('div');
    row.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px';
    groups[date].forEach(img => {
      const thumb = document.createElement('div');
      thumb.style.cssText = 'position:relative;flex-shrink:0';
      const imgEl = document.createElement('img');
      imgEl.src = apiBase + encodeURIComponent(img.filename);
      imgEl.style.cssText = 'width:72px;height:72px;object-fit:cover;border-radius:4px;border:1px solid var(--border);cursor:pointer';
      imgEl.title = img.filename;
      imgEl.onclick = () => {
        previewGalleryImage(img);
        openFullSizePreview(apiBase + encodeURIComponent(img.filename), img.filename);
      };
      // Star: always visible when starred (so favourites read at a glance),
      // otherwise revealed on hover like the delete button — keeps the grid
      // uncluttered when nothing is starred.
      const starBtn = document.createElement('button');
      const isStarred = !!img.starred;
      starBtn.textContent = isStarred ? '\u2605' : '\u2606';
      starBtn.title = isStarred ? 'Unstar this image' : 'Star this image';
      starBtn.style.cssText = 'position:absolute;top:-4px;left:-4px;width:18px;height:18px;border-radius:50%;' +
        'border:1px solid var(--border);background:var(--surface2);font-size:12px;line-height:1;cursor:pointer;padding:0;' +
        (isStarred ? 'color:#f5c542;display:block' : 'color:var(--text-dim);display:none');
      starBtn.onclick = async (e) => {
        e.stopPropagation();
        const next = !img.starred;
        try {
          const r = await fetch('/api/images/' + encodeURIComponent(img.filename) + '/star', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ starred: next }),
          });
          const j = await r.json().catch(() => ({}));
          if (j.success) {
            img.starred = next;
            renderImageGallery();
          }
        } catch (err) { /* leave the star as it was */ }
      };
      const delBtn = document.createElement('button');
      delBtn.textContent = '×';
      delBtn.style.cssText = 'position:absolute;top:-4px;right:-4px;width:18px;height:18px;border-radius:50%;border:1px solid var(--border);background:var(--surface2);color:var(--text-dim);font-size:13px;line-height:1;cursor:pointer;display:none;padding:0';
      delBtn.title = 'Delete image';
      delBtn.onclick = async (e) => {
        e.stopPropagation();
        if (!confirm('Delete this image? This cannot be undone.')) return;
        try {
          const resp = await fetch('/api/images/' + encodeURIComponent(img.filename), { method: 'DELETE' });
          if (resp.ok) {
            galleryImages = galleryImages.filter(g => g.filename !== img.filename);
            genSceneHistory = genSceneHistory.filter(h => h.image_path !== img.filename);
            // Clear preview if the deleted image was being previewed
            if (lastPreviewedImage && lastPreviewedImage.filename === img.filename) {
              lastPreviewedImage = null;
              document.getElementById('genScenePreviewWrap').style.display = 'none';
              document.getElementById('genSceneInsertBtn').style.display = 'none';
              document.getElementById('genSceneBgBtn').style.display = 'none';
            }
            renderImageGallery();
            renderGenSceneHistory();
          }
        } catch (e) { console.error('Delete failed:', e); }
      };
      thumb.onmouseenter = () => {
        delBtn.style.display = 'block';
        if (!isStarred) starBtn.style.display = 'block';
      };
      thumb.onmouseleave = () => {
        delBtn.style.display = 'none';
        if (!isStarred) starBtn.style.display = 'none';
      };
      thumb.appendChild(imgEl);
      thumb.appendChild(starBtn);
      thumb.appendChild(delBtn);
      row.appendChild(thumb);
    });
    container.appendChild(row);
  });

  // Pagination controls
  if (totalPages > 1) {
    const pager = document.createElement('div');
    pager.style.cssText = 'display:flex;align-items:center;justify-content:center;gap:12px;margin-top:10px;padding:6px 0;font-size:12px;color:var(--text-dim)';

    const prevBtn = document.createElement('button');
    prevBtn.textContent = '◀ Prev';
    prevBtn.style.cssText = 'padding:3px 10px;border-radius:4px;border:1px solid var(--border);background:var(--surface2);color:var(--text);cursor:pointer;font-size:12px';
    prevBtn.disabled = galleryPage === 0;
    if (prevBtn.disabled) prevBtn.style.opacity = '0.4';
    prevBtn.onclick = () => { galleryPage--; renderImageGallery(); };

    const pageLabel = document.createElement('span');
    pageLabel.textContent = `Page ${galleryPage + 1} / ${totalPages}`;

    const nextBtn = document.createElement('button');
    nextBtn.textContent = 'Next ▶';
    nextBtn.style.cssText = 'padding:3px 10px;border-radius:4px;border:1px solid var(--border);background:var(--surface2);color:var(--text);cursor:pointer;font-size:12px';
    nextBtn.disabled = galleryPage >= totalPages - 1;
    if (nextBtn.disabled) nextBtn.style.opacity = '0.4';
    nextBtn.onclick = () => { galleryPage++; renderImageGallery(); };

    pager.appendChild(prevBtn);
    pager.appendChild(pageLabel);
    pager.appendChild(nextBtn);
    container.appendChild(pager);
  }
}

async function doAutogenPrompt() {
  const statusEl = document.getElementById('genSceneStatus');
  const btn = document.getElementById('genSceneAutogenBtn');
  const lastMsgs = rpMessages;
  const recent = lastMsgs.map(m => ({  // server windows to caption_window
    role: m.role || m.speaker || 'user',
    speaker: m.speaker || m.name || '',
    content: m.content || '',
  }));
  if (recent.length === 0) {
    statusEl.textContent = '⚠ No messages to analyze';
    return;
  }
  btn.disabled = true;
  btn.textContent = 'Thinking...';
  statusEl.textContent = '⏳ Asking auto-gen LLM for a scene prompt...';
  try {
    const r = await fetch('/api/imagegen/auto-prompt', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: recent, session_id: rpActiveSessionId }),
    });
    // a plain-text 500 ("Internal Server Error") must not die on JSON.parse
    const j = await r.json().catch(() => ({ success: false, error: 'Server error (HTTP ' + r.status + ')' }));
    if (!j.success) {
      statusEl.textContent = '✗ ' + (j.error || 'Autogen failed');
    } else if (j.skipped || !j.prompt) {
      statusEl.textContent = '⏭ LLM said SKIP — not visually interesting enough';
    } else {
      document.getElementById('genScenePrompt').value = j.prompt;
      statusEl.textContent = '✓ Prompt generated by LLM';
    }
  } catch (err) {
    statusEl.textContent = '✗ Error: ' + err.message;
  }
  btn.disabled = false;
  btn.textContent = '✨ Autogen';
}

async function doGenerateScene() {
  const promptText = document.getElementById('genScenePrompt').value.trim();
  if (!promptText) {
    document.getElementById('genSceneStatus').textContent = '⚠ Prompt is empty';
    return;
  }
  const negativeText = document.getElementById('genSceneNegative').value.trim();
  const btn = document.getElementById('genSceneBtn');
  const statusEl = document.getElementById('genSceneStatus');

  btn.disabled = true;
  btn.textContent = 'Generating...';
  statusEl.textContent = '⏳ Calling ComfyUI...';

  try {
    const body = { prompt: promptText, negative_prompt: negativeText, session_id: rpActiveSessionId || null, workflow_name: (document.getElementById('genSceneWorkflow') || {}).value || null, face_model: (document.getElementById('genSceneFace') || {}).value || null, ...getGenSceneSeedPayload(), ...getGenSceneResolution() };
    const r = await fetch('/api/generate-image', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    // a plain-text 500 ("Internal Server Error") must not die on JSON.parse
    const j = await r.json().catch(() => ({ success: false, error: 'Server error (HTTP ' + r.status + ')' }));
    if (!j.success) {
      statusEl.textContent = '✗ ' + (j.error || 'Generation failed');
      btn.disabled = false;
      btn.textContent = 'Generate';
      return;
    }
    statusEl.textContent = '✓ Image generated!';
    showGenSceneSeed(j.seed);
    pushGenSceneHistory(j.image_path, j.seed, promptText);
    // Show preview
    const apiBase = '/api/rp/images/';
    const preview = document.getElementById('genScenePreview');
    preview.src = apiBase + encodeURIComponent(j.image_path);
    document.getElementById('genScenePreviewWrap').style.display = 'block';

    // Set as previewed image (no auto-insert to chat)
    lastPreviewedImage = { filename: j.image_path, prompt: promptText, seed: j.seed, starred: false };
    updateGenSceneStarBtn();
    document.getElementById('genSceneInsertBtn').style.display = '';
    document.getElementById('genSceneBgBtn').style.display = '';

    btn.disabled = false;
    btn.textContent = 'Generate';
    // Show regenerate button after successful generation
    document.getElementById('genSceneRegenBtn').style.display = '';
    document.getElementById('genSceneDeleteBtn').style.display = '';
    document.getElementById('genSceneStarBtn').style.display = '';
  } catch (err) {
    statusEl.textContent = '✗ Error: ' + err.message;
    btn.disabled = false;
    btn.textContent = 'Generate';
  }
}

// ─── VN Image Balloon Builder ──────────────────
function buildImageBalloon(imagePath, apiBase, index, deleteFn, promptText, seed) {
  const balloon = document.createElement('div');
  balloon.className = 'msg-image-balloon';
  const img = document.createElement('img');
  img.src = apiBase + encodeURIComponent(imagePath);
  img.alt = 'scene image';
  img.onclick = () => openImageLightbox(img.src, promptText, seed);
  balloon.appendChild(img);
  const delLink = document.createElement('a');
  delLink.className = 'balloon-delete';
  delLink.textContent = 'delete';
  delLink.onclick = (e) => { e.stopPropagation(); deleteFn(index); };
  balloon.appendChild(delLink);
  return balloon;
 }

async function doRegenerateScene() {
  const promptText = document.getElementById('genScenePrompt').value.trim();
  if (!promptText) {
    document.getElementById('genSceneStatus').textContent = '⚠ Prompt is empty';
    return;
  }
  const negativeText = document.getElementById('genSceneNegative').value.trim();
  const btn = document.getElementById('genSceneRegenBtn');
  const statusEl = document.getElementById('genSceneStatus');

  btn.disabled = true;
  btn.textContent = 'Regenerating...';
  statusEl.textContent = '⏳ Calling ComfyUI...';

  try {
    const body = { prompt: promptText, negative_prompt: negativeText, session_id: rpActiveSessionId || null, workflow_name: (document.getElementById('genSceneWorkflow') || {}).value || null, face_model: (document.getElementById('genSceneFace') || {}).value || null, ...getGenSceneSeedPayload(), ...getGenSceneResolution() };
    const r = await fetch('/api/generate-image', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    // a plain-text 500 ("Internal Server Error") must not die on JSON.parse
    const j = await r.json().catch(() => ({ success: false, error: 'Server error (HTTP ' + r.status + ')' }));
    if (!j.success) {
      statusEl.textContent = '✗ ' + (j.error || 'Generation failed');
      btn.disabled = false;
      btn.textContent = '↻ Regenerate';
      return;
    }
    statusEl.textContent = '✓ Image regenerated!';
    showGenSceneSeed(j.seed);
    pushGenSceneHistory(j.image_path, j.seed, promptText);
    // Show preview
    const apiBase = '/api/rp/images/';
    const preview = document.getElementById('genScenePreview');
    preview.src = apiBase + encodeURIComponent(j.image_path);
    document.getElementById('genScenePreviewWrap').style.display = 'block';

    // Set as previewed image (no auto-insert to chat)
    lastPreviewedImage = { filename: j.image_path, prompt: promptText, seed: j.seed, starred: false };
    updateGenSceneStarBtn();
    document.getElementById('genSceneInsertBtn').style.display = '';
    document.getElementById('genSceneBgBtn').style.display = '';

    btn.disabled = false;
    btn.textContent = '↻ Regenerate';
  } catch (err) {
    statusEl.textContent = '✗ Error: ' + err.message;
    btn.disabled = false;
    btn.textContent = '↻ Regenerate';
  }
}

function insertPreviewedToChat() {
  if (!lastPreviewedImage) return;
  const { filename, prompt, seed } = lastPreviewedImage;
  const promptText = prompt || '';

  const clientId = 'gen_' + (++_clientMsgCounter) + '_' + Date.now();
  lastGenSceneClientId = clientId;
  addRPMessage('user', '', null, null, clientId, filename, promptText);
  if (rpWS && rpWS.readyState === WebSocket.OPEN) {
    rpWS.send(JSON.stringify({ type: 'user_message', content: '', directed_to: null, client_msg_id: clientId, image_path: filename, image_prompt: promptText, seed: seed }));
  }

  // Update preview to confirm insertion
  document.getElementById('genSceneStatus').textContent = '✓ Inserted to chat!';
  // Keep insert button visible in case user wants to insert again
}

// ── Send previewed ComfyUI image to background panel ──
async function sendPreviewedToBackground() {
  if (!lastPreviewedImage) return;
  const { filename } = lastPreviewedImage;

  try {
    // Move the file from generated pool to bg pool (renames on disk)
    const resp = await fetch('/api/images/' + encodeURIComponent(filename) + '/to-background', { method: 'POST' });
    const data = await resp.json();
    if (data.error) {
      document.getElementById('genSceneStatus').textContent = '✗ ' + data.error;
      return;
    }

    // Add to bg list, apply, and persist to session
    const list = getBgList();
    if (!list.includes(data.url)) {
      list.push(data.url);
      setBgList(list);
    }
    applyBgImage(data.url, null);
    persistSessionBg(data.url);
    renderBgPanel();

    // Reload gallery so the moved image disappears from generated thumbnails
    loadImageGallery();

    // Clear preview since the source file no longer exists at old path
    lastPreviewedImage = null;
    document.getElementById('genScenePreviewWrap').style.display = 'none';
    document.getElementById('genSceneInsertBtn').style.display = 'none';
    document.getElementById('genSceneBgBtn').style.display = 'none';
    document.getElementById('genSceneRegenBtn').style.display = 'none';

    document.getElementById('genSceneStatus').textContent = '✓ Moved to background!';
  } catch (err) {
    document.getElementById('genSceneStatus').textContent = '✗ Error: ' + err.message;
  }
}

// ── Gallery thumbnail click: fill fields + show preview ──
// ── Full-size preview lightbox ─────────────────────────────────────
// Any image clicked in the Generate Scene window shows full size; click
// or Esc closes. Backdrop is the app's dark theme, image fits the
// viewport at natural size.
// Star toggle for the image in the preview — the same favourite flag the
// gallery thumbs use, so a starred generation shows in "⭐ Starred".
function updateGenSceneStarBtn() {
  const btn = document.getElementById('genSceneStarBtn');
  if (!btn) return;
  const starred = !!(lastPreviewedImage && lastPreviewedImage.starred);
  btn.textContent = starred ? '★ Starred' : '☆ Star';
  btn.style.color = starred ? '#f5c542' : '';
  btn.title = starred ? 'Unstar this image' : 'Star this image as a favourite';
}

async function togglePreviewedStar() {
  const file = (lastPreviewedImage && lastPreviewedImage.filename) || null;
  if (!file) return;
  const next = !lastPreviewedImage.starred;
  try {
    const r = await fetch('/api/images/' + encodeURIComponent(file) + '/star', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ starred: next }),
    });
    const j = await r.json().catch(() => ({}));
    if (j.success) {
      lastPreviewedImage.starred = next;
      updateGenSceneStarBtn();
      loadImageGallery();   // the thumb's star glyph must follow
    }
  } catch (e) { /* leave the star as it was */ }
}


// Delete the image currently shown in the preview — the just-generated
// one, or whichever gallery/history thumb was last loaded into it.
async function deletePreviewedImage() {
  const file = (lastPreviewedImage && lastPreviewedImage.filename) || null;
  if (!file) return;
  if (!confirm('Delete this image? This cannot be undone.')) return;
  try {
    const resp = await fetch('/api/images/' + encodeURIComponent(file), { method: 'DELETE' });
    if (!resp.ok) return;
    lastPreviewedImage = null;
    document.getElementById('genScenePreviewWrap').style.display = 'none';
    document.getElementById('genSceneInsertBtn').style.display = 'none';
    document.getElementById('genSceneBgBtn').style.display = 'none';
    document.getElementById('genSceneRegenBtn').style.display = 'none';
    document.getElementById('genSceneDeleteBtn').style.display = 'none';
    document.getElementById('genSceneStarBtn').style.display = 'none';
    document.getElementById('genSceneStatus').textContent = 'Image deleted';
    genSceneHistory = genSceneHistory.filter(h => h.image_path !== file);
    renderGenSceneHistory();
    loadImageGallery();
  } catch (e) { /* leave the preview as it is */ }
}


function openFullSizePreview(src, title) {
  if (!src) return;
  closeFullSizePreview();
  const overlay = document.createElement('div');
  overlay.id = 'genFullSizeOverlay';
  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,0.88);z-index:3000;display:flex;align-items:center;justify-content:center;cursor:zoom-out';
  overlay.title = 'Click anywhere to close';
  const img = document.createElement('img');
  img.src = src;
  img.style.cssText = 'max-width:95vw;max-height:95vh;object-fit:contain;border-radius:6px;box-shadow:0 8px 40px rgba(0,0,0,0.6)';
  if (title) img.title = title;
  overlay.appendChild(img);
  overlay.onclick = closeFullSizePreview;
  document.body.appendChild(overlay);
  document.addEventListener('keydown', _fullSizeEsc);
}

function _fullSizeEsc(e) {
  if (e.key === 'Escape') closeFullSizePreview();
}

function closeFullSizePreview() {
  const overlay = document.getElementById('genFullSizeOverlay');
  if (overlay) overlay.remove();
  document.removeEventListener('keydown', _fullSizeEsc);
}


function previewGalleryImage(img) {
  const apiBase = '/api/rp/images/';

  // Fill prompt field if available
  if (img.prompt) {
    document.getElementById('genScenePrompt').value = img.prompt;
  }
  if (img.negative_prompt) {
    document.getElementById('genSceneNegative').value = img.negative_prompt;
  }
  // Fill seed if available
  if (img.seed !== null && img.seed !== undefined) {
    document.getElementById('genSceneAutoSeed').checked = false;
    onGenSceneAutoSeedChange();
    document.getElementById('genSceneSeed').value = img.seed;
  }

  // Show preview
  const preview = document.getElementById('genScenePreview');
  preview.src = apiBase + encodeURIComponent(img.filename);
  document.getElementById('genScenePreviewWrap').style.display = 'block';

  // Set as last previewed image
  lastPreviewedImage = { filename: img.filename, prompt: img.prompt || '', seed: img.seed, starred: !!img.starred };
  updateGenSceneStarBtn();
  document.getElementById('genSceneInsertBtn').style.display = '';
  document.getElementById('genSceneBgBtn').style.display = '';
  document.getElementById('genSceneRegenBtn').style.display = '';
  document.getElementById('genSceneDeleteBtn').style.display = '';
  document.getElementById('genSceneStarBtn').style.display = '';

  // Update status
  document.getElementById('genSceneStatus').textContent = '';
}

// click the main preview image → full size
document.addEventListener('DOMContentLoaded', () => {
  const preview = document.getElementById('genScenePreview');
  if (preview) {
    preview.style.cursor = 'zoom-in';
    preview.onclick = () => openFullSizePreview(preview.src);
  }
});

// ─── Boot (runs after all scripts loaded) ───────
loadCardList();
loadRPSessions();  // RP is the only mode: the sidebar list must load here
                   // (in the parent this ran via switchMode('rp') on tab click)
connectRPWS(null, null);  // bare socket: the status pill reflects the backend
