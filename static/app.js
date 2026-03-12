/**
 * AGVS — AntiGravity Voice Summarizer — Frontend Logic
 */

// ── State ──────────────────────────────────────────────────────────────────
let sessionId = null;
let slideCount = 0;
let resultsData = [];

// ── Init ───────────────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  checkApiStatus();
  initDropZone();
});

async function checkApiStatus() {
  const pill = document.getElementById("apiStatus");
  try {
    const r = await fetch("/api/status");
    const d = await r.json();
    if (d.gemini_api_key_configured) {
      pill.textContent = "✓ Gemini Ready";
      pill.className = "status-pill ok";
    } else {
      pill.textContent = "⚠ Gemini Key Missing";
      pill.className = "status-pill warn";
    }
  } catch {
    pill.textContent = "⚠ Server Offline";
    pill.className = "status-pill error";
  }
}

// ── Drop Zone ──────────────────────────────────────────────────────────────
function initDropZone() {
  const zone = document.getElementById("dropZone");
  const input = document.getElementById("fileInput");

  zone.addEventListener("click", () => input.click());
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("dragover"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
  zone.addEventListener("drop", (e) => {
    e.preventDefault();
    zone.classList.remove("dragover");
    const file = e.dataTransfer.files[0];
    if (file) uploadFile(file);
  });

  input.addEventListener("change", () => {
    if (input.files[0]) uploadFile(input.files[0]);
  });
}

// ── Upload ─────────────────────────────────────────────────────────────────
async function uploadFile(file) {
  if (!file.name.match(/\.(pptx?|pdf|docx?)$/i)) {
    alert("Please upload a .pptx, .pdf, or .docx file.");
    return;
  }

  const formData = new FormData();
  formData.append("file", file);

  const zone = document.getElementById("dropZone");
  zone.innerHTML = `<div style="padding:1rem; color:var(--text-dim)">
    <div class="wave-ring" style="position:relative;width:40px;height:40px;margin:0 auto 1rem;border-radius:50%;border:2px solid var(--purple);animation:pulse 1.5s ease-out infinite"></div>
    Uploading ${file.name}…
  </div>`;

  try {
    const r = await fetch("/api/upload", { method: "POST", body: formData });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Upload failed");

    sessionId = d.session_id;
    slideCount = d.slide_count;

    // Show file info
    document.getElementById("fileName").textContent = d.filename;
    document.getElementById("slideCount").textContent = `${d.slide_count} sections/pages`;
    document.getElementById("fileInfo").classList.remove("hidden");

    // Restore drop zone
    document.getElementById("dropZone").innerHTML = buildSuccessDropZone(file.name);

    // Show config
    document.getElementById("configPanel").classList.remove("hidden");

  } catch (err) {
    alert("Upload error: " + err.message);
    location.reload();
  }
}

function buildSuccessDropZone(name) {
  return `
    <div class="upload-icon">
      <svg viewBox="0 0 64 64" fill="none">
        <circle cx="32" cy="32" r="28" stroke="url(#sg)" stroke-width="2.5"/>
        <path d="M22 32l7 7 13-13" stroke="url(#sg)" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>
        <defs><linearGradient id="sg" x1="4" y1="4" x2="60" y2="60"><stop stop-color="#34d399"/><stop offset="1" stop-color="#60a5fa"/></linearGradient></defs>
      </svg>
    </div>
    <p class="upload-title" style="color:var(--green)">File ready</p>
    <p class="upload-sub">${name}</p>
    <p class="upload-note"><a href="#" onclick="location.reload()" style="color:var(--text-muted);font-size:0.72rem">Change file</a></p>
  `;
}

// ── Process ────────────────────────────────────────────────────────────────
async function startProcessing() {
  if (!sessionId) { alert("Please upload a file first."); return; }

  const summaryLength = document.getElementById("summaryLength").value;
  const language = document.getElementById("language").value;
  const voiceProfile = document.getElementById("voiceProfile").value;

  // Switch to processing view
  showStep("stepProcessing");

  try {
    const r = await fetch("/api/process", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, summary_length: summaryLength, language, voice_profile: voiceProfile }),
    });

    // Poll progress via status hint — since it's a blocking call,
    // we simulate incremental progress with animation
    animateProgress();

    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Processing failed");

    resultsData = d.results;
    renderResults(resultsData, d.zip_available);
    showStep("stepResults");

  } catch (err) {
    alert("Processing error: " + err.message);
    showStep("stepUpload");
  }
}

let _progressInterval = null;
function animateProgress() {
  let pct = 0;
  const bar = document.getElementById("progressBar");
  const txt = document.getElementById("progressText");
  const msgs = [
    "Extracting slide text…",
    "Sending to Gemini AI…",
    "Summarizing content…",
    "Detecting executable code…",
    "Generating SSML…",
    "Synthesizing voice narration…",
    "Packaging output…",
  ];
  let msgIdx = 0;
  _progressInterval = setInterval(() => {
    pct = Math.min(pct + (Math.random() * 3.5), 90);
    bar.style.width = pct + "%";
    if (pct > (msgIdx + 1) * (90 / msgs.length)) {
      msgIdx = Math.min(msgIdx + 1, msgs.length - 1);
      txt.textContent = msgs[msgIdx];
    }
  }, 400);
}

function finishProgress() {
  clearInterval(_progressInterval);
  document.getElementById("progressBar").style.width = "100%";
  document.getElementById("progressText").textContent = "Done!";
}

// ── Render Results ──────────────────────────────────────────────────────────
function renderResults(results, zipAvailable) {
  finishProgress();

  const grid = document.getElementById("slidesGrid");
  grid.innerHTML = "";

  // Stats
  const totalSlides = results.length;
  const withWarnings = results.filter(r => r.warnings?.length).length;
  const avgConf = results.reduce((s, r) => s + (r.aggregate_confidence || 0), 0) / (results.length || 1);
  const codeSlides = results.filter(r => r.warnings?.includes("contains_code_removed")).length;

  renderStats(totalSlides, withWarnings, avgConf, codeSlides);

  // Summary line
  const line = withWarnings
    ? `${totalSlides} sections/pages processed — ${codeSlides} contained code (safely redacted).`
    : `All ${totalSlides} sections/pages processed successfully.`;
  document.getElementById("resultsSummaryLine").textContent = line;

  // Download button
  document.getElementById("downloadBtn").style.display = zipAvailable ? "inline-flex" : "none";

  // Cards
  const template = document.getElementById("slideCardTemplate");
  results.forEach((result, i) => {
    const card = template.content.cloneNode(true);
    populateCard(card, result, i);
    grid.appendChild(card);
  });

  // Animate confidence rings after DOM insertion
  requestAnimationFrame(() => animateConfidenceRings());

  // Wire up tab buttons
  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      const panel = btn.dataset.tab;
      const parent = btn.closest(".ssml-content");
      parent.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      parent.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
      btn.classList.add("active");
      parent.querySelector(`[data-panel="${panel}"]`).classList.add("active");
    });
  });
}

function renderStats(total, warnings, avgConf, code) {
  const bar = document.getElementById("statsBar");
  const items = [
    { val: total,              label: "Sections/Pages" },
    { val: `${(avgConf*100).toFixed(0)}%`, label: "Avg Confidence" },
    { val: code || 0,          label: "Code Redacted" },
    { val: warnings,           label: "Pages w/ Warnings" },
  ];
  bar.innerHTML = items.map(it => `
    <div class="stat-card">
      <div class="stat-val">${it.val}</div>
      <div class="stat-label">${it.label}</div>
    </div>
  `).join("");
}

function populateCard(card, result, cardIdx) {
  const slideNum = (result.slide_index ?? cardIdx) + 1;
  card.querySelector(".slide-num").textContent = slideNum;
  card.querySelector(".slide-label").textContent = "Sec/Page";

  // Title (from first 50 chars of original snippet or default)
  const snippet = result.original_text_snippet || "";
  const titleLine = snippet.split("\n")[0].replace("Title:", "").trim() || `Section ${slideNum}`;
  card.querySelector(".card-slide-title").textContent = titleLine.substring(0, 80);

  // Confidence ring
  const conf = result.aggregate_confidence ?? 0;
  card.querySelector(".conf-pct").textContent = Math.round(conf * 100) + "%";
  const arc = card.querySelector(".conf-arc");
  arc.dataset.target = Math.max(0, 94.25 - (94.25 * conf)); // dashoffset

  // Badges
  const badgeContainer = card.querySelector(".card-badges");
  const warnings = result.warnings || [];
  if (warnings.includes("contains_code_removed")) {
    badgeContainer.insertAdjacentHTML("beforeend", `<span class="badge badge-warning">⚠ Code Removed</span>`);
  }
  if (warnings.includes("low_confidence")) {
    badgeContainer.insertAdjacentHTML("beforeend", `<span class="badge badge-low">Low Confidence</span>`);
  }
  if (warnings.includes("api_error")) {
    badgeContainer.insertAdjacentHTML("beforeend", `<span class="badge badge-error">API Error</span>`);
  }
  if (!warnings.length) {
    badgeContainer.insertAdjacentHTML("beforeend", `<span class="badge badge-ok">✓ Clean</span>`);
  }

  // Summary
  card.querySelector(".summary-text").textContent = result.summary_text || "—";

  // Warning box
  if (warnings.includes("contains_code_removed")) {
    const wBox = card.querySelector(".warning-box");
    wBox.classList.remove("hidden");
    wBox.querySelector(".warning-detail").textContent = result.safety_explanation || "Executable content was detected and removed from the voice narration.";
  }

  // Transcript
  card.querySelector(".transcript-text").textContent = result.transcript || "—";

  // Audio
  const audioEl = card.querySelector(".audio-el");
  const playBtn = card.querySelector(".play-btn");
  const progress = card.querySelector(".audio-progress");
  const timeLabel = card.querySelector(".audio-time");
  const noAudio = card.querySelector(".no-audio-msg");
  const audioPlayer = card.querySelector(".audio-player-custom");

  if (result.audio_base64_mp3) {
    const ext = result.tts_engine === "pyttsx3" ? "wav" : "mp3";
    const mime = ext === "wav" ? "audio/wav" : "audio/mpeg";
    audioEl.src = `data:${mime};base64,${result.audio_base64_mp3}`;

    audioEl.addEventListener("timeupdate", () => {
      const pct = audioEl.duration ? (audioEl.currentTime / audioEl.duration) * 100 : 0;
      progress.style.width = pct + "%";
      timeLabel.textContent = formatTime(audioEl.currentTime);
    });

    audioEl.addEventListener("ended", () => {
      playBtn.querySelector(".icon-play").classList.remove("hidden");
      playBtn.querySelector(".icon-pause").classList.add("hidden");
      progress.style.width = "0%";
      timeLabel.textContent = "0:00";
    });

    // Click timeline to seek
    card.querySelector(".audio-timeline").addEventListener("click", (e) => {
      const rect = e.currentTarget.getBoundingClientRect();
      const ratio = (e.clientX - rect.left) / rect.width;
      if (audioEl.duration) audioEl.currentTime = ratio * audioEl.duration;
    });

    playBtn.addEventListener("click", () => togglePlay(audioEl, playBtn));
  } else {
    audioPlayer.classList.add("hidden");
    noAudio.classList.remove("hidden");
  }

  // SSML
  card.querySelector(".ssml-text").textContent = result.audio_ssml || "No SSML generated.";

  // JSON (exclude base64 to keep readable)
  const jsonCopy = { ...result };
  delete jsonCopy.audio_base64_mp3;
  card.querySelector(".json-text").textContent = JSON.stringify(jsonCopy, null, 2);

  // Per-sentence confidence
  const confTable = card.querySelector(".conf-table");
  const sentences = result.per_sentence_confidence || [];
  if (sentences.length) {
    confTable.innerHTML = sentences.map(s => {
      const pct = Math.round((s.confidence || 0) * 100);
      const color = pct >= 80 ? "var(--green)" : pct >= 60 ? "var(--amber)" : "var(--red)";
      return `
        <div class="conf-row">
          <div class="conf-row-text">${escHtml(s.sentence?.substring(0, 100) || "")}…</div>
          <div class="conf-row-bar"><div class="conf-row-fill" style="width:${pct}%;background:${color}"></div></div>
          <div class="conf-row-score" style="color:${color}">${pct}%</div>
        </div>
      `;
    }).join("");
  } else {
    confTable.innerHTML = `<p style="font-size:0.78rem;color:var(--text-muted)">No per-sentence data available.</p>`;
  }
}

function animateConfidenceRings() {
  document.querySelectorAll(".conf-arc").forEach(arc => {
    const target = parseFloat(arc.dataset.target ?? 94.25);
    arc.style.strokeDashoffset = target;
  });
}

// ── Audio Helpers ───────────────────────────────────────────────────────────
function togglePlay(audioEl, btn) {
  const iconPlay = btn.querySelector(".icon-play");
  const iconPause = btn.querySelector(".icon-pause");
  if (audioEl.paused) {
    // Pause all others
    document.querySelectorAll(".audio-el").forEach(a => {
      if (a !== audioEl && !a.paused) {
        a.pause();
        const b = a.closest(".audio-player-custom")?.querySelector(".play-btn");
        if (b) { b.querySelector(".icon-play").classList.remove("hidden"); b.querySelector(".icon-pause").classList.add("hidden"); }
      }
    });
    audioEl.play();
    iconPlay.classList.add("hidden");
    iconPause.classList.remove("hidden");
  } else {
    audioEl.pause();
    iconPlay.classList.remove("hidden");
    iconPause.classList.add("hidden");
  }
}

function formatTime(s) {
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60).toString().padStart(2, "0");
  return `${m}:${sec}`;
}

// ── Download ────────────────────────────────────────────────────────────────
async function downloadZip() {
  if (!sessionId) return;
  const a = document.createElement("a");
  a.href = `/api/download/${sessionId}`;
  a.download = "agvs_package.zip";
  a.click();
}

// ── Navigation ──────────────────────────────────────────────────────────────
function showStep(id) {
  document.querySelectorAll(".step").forEach(s => s.classList.add("hidden"));
  const step = document.getElementById(id);
  step.classList.remove("hidden");
  step.classList.add("active");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function resetApp() {
  sessionId = null;
  slideCount = 0;
  resultsData = [];
  location.reload();
}

// ── Utils ────────────────────────────────────────────────────────────────────
function escHtml(str) {
  return str.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;");
}

// ── Presentation Mode ────────────────────────────────────────────────────────
let presentIdx = 0;
const pOverlay = document.getElementById("presenterOverlay");
const pAudio = document.getElementById("presenterAudio");
const pPlayBtn = document.getElementById("presenterPlayPause");
const pProgress = document.getElementById("presentProgress");

function startPresentation() {
  if (!resultsData || !resultsData.length) return;
  // Pause any other playing audio
  document.querySelectorAll(".audio-el").forEach(a => a.pause());
  
  presentIdx = 0;
  pOverlay.classList.remove("hidden");
  renderPresentSlide(presentIdx);
}

function stopPresentation() {
  pOverlay.classList.add("hidden");
  pAudio.pause();
}

function renderPresentSlide(idx) {
  if (idx < 0 || idx >= resultsData.length) return;
  presentIdx = idx;
  const slide = resultsData[idx];
  
  const titleLine = slide.original_text_snippet?.split("\n")[0].replace("Title:", "").trim() || `Section ${idx+1}`;
  document.getElementById("presenterTitle").textContent = titleLine;
  document.getElementById("presenterText").textContent = slide.transcript || "No transcript available.";
  document.getElementById("presenterCounter").textContent = `Slide ${idx+1} / ${resultsData.length}`;
  
  const badge = document.getElementById("presenterBadge");
  const warnings = slide.warnings || [];
  if (warnings.includes("contains_code_removed")) {
    badge.className = "badge badge-warning";
    badge.textContent = "⚠ Code Removed";
    document.getElementById("presenterWarning").classList.remove("hidden");
    document.getElementById("presenterWarningText").textContent = slide.safety_explanation;
  } else {
    badge.className = "badge badge-ok";
    badge.textContent = "✓ Clean";
    document.getElementById("presenterWarning").classList.add("hidden");
  }

  // Audio setup
  pAudio.pause();
  pProgress.style.width = "0%";
  
  if (slide.audio_base64_mp3) {
    const ext = slide.tts_engine === "pyttsx3" ? "wav" : "mp3";
    pAudio.src = `data:audio/${ext};base64,${slide.audio_base64_mp3}`;
    pAudio.play().catch(e => console.warn("Auto-play blocked", e));
    pPlayBtn.textContent = "⏸ Pause";
  } else {
    pAudio.src = "";
    pPlayBtn.textContent = "No Audio";
  }
}

function nextPresentSlide() {
  if (presentIdx < resultsData.length - 1) {
    renderPresentSlide(presentIdx + 1);
  }
}

function prevPresentSlide() {
  if (presentIdx > 0) {
    renderPresentSlide(presentIdx - 1);
  }
}

function togglePresentAudio() {
  if (!pAudio.src) return;
  if (pAudio.paused) {
    pAudio.play();
    pPlayBtn.textContent = "⏸ Pause";
  } else {
    pAudio.pause();
    pPlayBtn.textContent = "▶ Play";
  }
}

// Auto-advance when audio finishes playing
if (pAudio) {
  pAudio.addEventListener("ended", () => {
    if (presentIdx < resultsData.length - 1) {
      nextPresentSlide();
    } else {
      pPlayBtn.textContent = "▶ Replay";
    }
  });

  pAudio.addEventListener("timeupdate", () => {
    const pct = pAudio.duration ? (pAudio.currentTime / pAudio.duration) * 100 : 0;
    pProgress.style.width = pct + "%";
  });
  
  // Click timeline to seek
  document.getElementById("presentLine").addEventListener("click", (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const ratio = (e.clientX - rect.left) / rect.width;
    if (pAudio.duration) pAudio.currentTime = ratio * pAudio.duration;
  });
}
