(() => {
  const root = document.documentElement;
  const themeToggleTop = document.getElementById("themeToggleTop");
  const themeToggleBottom = document.getElementById("themeToggleBottom");

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    if (themeToggleBottom) {
      themeToggleBottom.textContent = theme === "dark" ? "切换浅色纸面" : "切换深色蓝图";
    }
    try { localStorage.setItem("curve-web-theme", theme); } catch (_) {}
  }

  let initialTheme = "light";
  try {
    const saved = localStorage.getItem("curve-web-theme");
    if (saved === "light" || saved === "dark") initialTheme = saved;
  } catch (_) {}
  applyTheme(initialTheme);

  const toggleTheme = () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
  };
  themeToggleTop?.addEventListener("click", toggleTheme);
  themeToggleBottom?.addEventListener("click", toggleTheme);

  // =========================================================================
  // Download Dropdown Menus (macOS & Windows)
  // =========================================================================
  const dlWraps = Array.from(document.querySelectorAll(".dl-wrap"));

  function closeDlMenus() {
    dlWraps.forEach((wrap) => {
      wrap.classList.remove("is-open");
      const trigger = wrap.querySelector(".dl-trigger");
      if (trigger) trigger.setAttribute("aria-expanded", "false");
    });
  }

  dlWraps.forEach((wrap) => {
    const trigger = wrap.querySelector(".dl-trigger");
    if (!trigger) return;
    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = !wrap.classList.contains("is-open");
      closeDlMenus();
      if (willOpen) {
        wrap.classList.add("is-open");
        trigger.setAttribute("aria-expanded", "true");
      }
    });
    wrap.querySelectorAll('a[role="menuitem"]').forEach((a) => {
      a.addEventListener("click", closeDlMenus);
    });
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".dl-wrap")) closeDlMenus();
  });

  // =========================================================================
  // Section 03 — Interactive Workbench Mockup + Synced Control Strip
  // =========================================================================
  const canvasEntries = [
    { src: "./assets/interface/阻尼振荡与包络.png", name: "阻尼振荡与包络" },
    { src: "./assets/interface/双共振光谱.png", name: "双共振光谱" }
  ];
  const panelEntries = [
    { src: "./assets/interface/图形.png", name: "图形" },
    { src: "./assets/interface/坐标轴.png", name: "坐标轴" },
    { src: "./assets/interface/计算.png", name: "计算" },
    { src: "./assets/interface/拟合.png", name: "拟合" },
    { src: "./assets/interface/处理.png", name: "处理" },
    { src: "./assets/interface/导出.png", name: "导出" }
  ];

  // Preload mockup layers
  [...canvasEntries, ...panelEntries].forEach((item) => {
    const img = new Image();
    img.src = item.src;
  });

  const docTabs = Array.from(document.querySelectorAll(".mockup-doc-tab"));
  const panelTabs = Array.from(document.querySelectorAll(".mockup-tab"));
  const wbCanvasBtns = Array.from(document.querySelectorAll("[data-wb-canvas]"));
  const wbPanelBtns = Array.from(document.querySelectorAll("[data-wb-panel]"));
  const mockupCanvasImg = document.getElementById("mockupCanvasImg");
  const mockupPanelImg = document.getElementById("mockupPanelImg");
  const mockupTabsWrap = document.getElementById("mockupTabs");
  const wbStatus = document.getElementById("wbStatus");
  const wbCycleToggle = document.getElementById("wbCycleToggle");
  const wbCycleText = document.getElementById("wbCycleText");

  let canvasIdx = 0;
  let panelIdx = 0;
  let hoverPauseCanvas = false;
  let hoverPausePanel = false;
  let autoCycleEnabled = true;

  function updateWorkbenchStatus() {
    if (!wbStatus) return;
    const cNum = String(canvasIdx + 1).padStart(2, "0");
    const pNum = String(panelIdx + 1).padStart(2, "0");
    wbStatus.textContent = `CANVAS ${cNum} / ${canvasEntries[canvasIdx].name} · PANEL ${pNum} / ${panelEntries[panelIdx].name}`;
  }

  function showCanvas(i) {
    canvasIdx = i;
    docTabs.forEach((t, j) => t.classList.toggle("active", i === j));
    wbCanvasBtns.forEach((b, j) => {
      b.classList.toggle("is-active", i === j);
      b.setAttribute("aria-selected", String(i === j));
    });
    if (mockupCanvasImg) mockupCanvasImg.src = canvasEntries[i].src;
    updateWorkbenchStatus();
  }

  function showPanel(i) {
    panelIdx = i;
    panelTabs.forEach((t, j) => t.classList.toggle("active", i === j));
    wbPanelBtns.forEach((b, j) => {
      b.classList.toggle("is-active", i === j);
      b.setAttribute("aria-selected", String(i === j));
    });
    if (mockupPanelImg) mockupPanelImg.src = panelEntries[i].src;
    updateWorkbenchStatus();
  }

  function setAutoCycle(enabled) {
    autoCycleEnabled = enabled;
    if (wbCycleToggle) {
      wbCycleToggle.classList.toggle("is-paused", !enabled);
      wbCycleToggle.setAttribute("aria-pressed", String(enabled));
    }
    if (wbCycleText) {
      wbCycleText.textContent = enabled ? "AUTO CYCLE · ON" : "AUTO CYCLE · PAUSED";
    }
  }

  wbCycleToggle?.addEventListener("click", () => setAutoCycle(!autoCycleEnabled));

  docTabs.forEach((tab, i) => {
    tab.addEventListener("mouseenter", () => { hoverPauseCanvas = true; showCanvas(i); });
    tab.addEventListener("mouseleave", () => { hoverPauseCanvas = false; });
    tab.addEventListener("click", () => { setAutoCycle(false); showCanvas(i); });
    tab.addEventListener("focus", () => { hoverPauseCanvas = true; showCanvas(i); });
    tab.addEventListener("blur", () => { hoverPauseCanvas = false; });
  });

  wbCanvasBtns.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      setAutoCycle(false);
      showCanvas(i);
    });
  });

  mockupTabsWrap?.addEventListener("mouseenter", () => { hoverPausePanel = true; });
  mockupTabsWrap?.addEventListener("mouseleave", () => { hoverPausePanel = false; });

  panelTabs.forEach((tab, i) => {
    tab.addEventListener("mouseenter", () => { hoverPausePanel = true; showPanel(i); });
    tab.addEventListener("click", () => { setAutoCycle(false); showPanel(i); });
    tab.addEventListener("focus", () => { hoverPausePanel = true; showPanel(i); });
    tab.addEventListener("blur", () => { hoverPausePanel = false; });
  });

  wbPanelBtns.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      setAutoCycle(false);
      showPanel(i);
    });
  });

  setInterval(() => {
    if (autoCycleEnabled && !hoverPauseCanvas) {
      showCanvas((canvasIdx + 1) % canvasEntries.length);
    }
  }, 2200);

  setInterval(() => {
    if (autoCycleEnabled && !hoverPausePanel) {
      showPanel((panelIdx + 1) % panelEntries.length);
    }
  }, 1600);

  // =========================================================================
  // Section 04 — AI Demo Video Playback Controls & IntersectionObserver
  // =========================================================================
  const aiVideo = document.getElementById("aiVideo");
  const videoPlayToggle = document.getElementById("videoPlayToggle");
  const videoRestart = document.getElementById("videoRestart");
  let userPausedVideo = false;

  function syncVideoButton() {
    if (!aiVideo || !videoPlayToggle) return;
    videoPlayToggle.textContent = aiVideo.paused ? "PLAY ▶" : "PAUSE";
  }

  if (aiVideo) {
    aiVideo.addEventListener("play", syncVideoButton);
    aiVideo.addEventListener("pause", syncVideoButton);

    videoPlayToggle?.addEventListener("click", () => {
      if (aiVideo.paused) {
        userPausedVideo = false;
        aiVideo.play().catch(() => {});
      } else {
        userPausedVideo = true;
        aiVideo.pause();
      }
    });

    videoRestart?.addEventListener("click", () => {
      userPausedVideo = false;
      aiVideo.currentTime = 0;
      aiVideo.play().catch(() => {});
    });

    if ("IntersectionObserver" in window) {
      const observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting && !userPausedVideo) {
              aiVideo.play().catch(() => {});
            } else if (!entry.isIntersecting) {
              aiVideo.pause();
            }
          }
        },
        { threshold: 0.2 }
      );
      observer.observe(aiVideo);
    }
  }

  // =========================================================================
  // Section 05 — 12 Scientific Gallery Plates & Lightbox Navigation
  // =========================================================================
  const galleryItems = [
    { src: "./assets/gallery/01四轴双峰光谱.png", name: "四轴双峰光谱" },
    { src: "./assets/gallery/02高斯拟合与不确定度.png", name: "高斯拟合与不确定度" },
    { src: "./assets/gallery/03多峰拟合.png", name: "多峰拟合" },
    { src: "./assets/gallery/04加权双通道标定.png", name: "加权双通道标定" },
    { src: "./assets/gallery/05三模耦合与避免交叉.png", name: "三模耦合与避免交叉" },
    { src: "./assets/gallery/06重复测量与参考阈值.png", name: "重复测量与参考阈值" },
    { src: "./assets/gallery/07对数剂量响应.png", name: "对数剂量响应" },
    { src: "./assets/gallery/08瞬态信号平滑.png", name: "瞬态信号平滑" },
    { src: "./assets/gallery/09积分面积.png", name: "积分面积" },
    { src: "./assets/gallery/10多子图响应图谱.png", name: "多子图响应图谱" },
    { src: "./assets/gallery/11分组柱图与误差棒.png", name: "分组柱图与误差棒" },
    { src: "./assets/gallery/12三维科学曲面.png", name: "三维科学曲面" }
  ];

  const galleryGrid = document.getElementById("galleryGrid");
  if (galleryGrid) {
    galleryGrid.innerHTML = galleryItems
      .map((item, i) => {
        const idx = String(i + 1).padStart(2, "0");
        return `
          <button type="button" class="plate-card" data-gallery-index="${i}" aria-label="放大检视 ${idx} ${item.name}">
            <div class="plate-well">
              <img loading="lazy" src="${item.src}" alt="${item.name}" />
            </div>
            <div class="plate-meta">
              <span class="plate-title-group">
                <span class="plate-idx">${idx}</span>
                <span class="plate-name">${item.name}</span>
              </span>
              <span class="plate-arrow" aria-hidden="true">↗</span>
            </div>
          </button>
        `;
      })
      .join("");
  }

  // Lightbox Controller
  const lightbox = document.getElementById("lightbox");
  const lightboxImg = document.getElementById("lightboxImg");
  const lightboxCaption = document.getElementById("lightboxCaption");
  const lightboxClose = document.getElementById("lightboxClose");
  const lightboxPrev = document.getElementById("lightboxPrev");
  const lightboxNext = document.getElementById("lightboxNext");
  let activeGalleryIndex = -1;

  function openLightbox(src, caption, galleryIdx = -1) {
    if (!lightbox || !lightboxImg) return;
    activeGalleryIndex = galleryIdx;
    lightboxImg.src = src;
    lightboxImg.alt = caption || "Curve 图表预览";
    if (lightboxCaption) lightboxCaption.textContent = caption || "PREVIEW";
    const isGallery = galleryIdx >= 0;
    if (lightboxPrev) lightboxPrev.hidden = !isGallery;
    if (lightboxNext) lightboxNext.hidden = !isGallery;
    lightbox.classList.add("is-open");
    lightbox.setAttribute("aria-hidden", "false");
  }

  function openGalleryPlate(i) {
    const idx = (i + galleryItems.length) % galleryItems.length;
    const item = galleryItems[idx];
    const num = String(idx + 1).padStart(2, "0");
    openLightbox(item.src, `PLATE ${num} / ${galleryItems.length} · ${item.name}`, idx);
  }

  function closeLightbox() {
    if (!lightbox) return;
    lightbox.classList.remove("is-open");
    lightbox.setAttribute("aria-hidden", "true");
    activeGalleryIndex = -1;
  }

  document.querySelectorAll("[data-lightbox]").forEach((el) => {
    el.addEventListener("click", () => {
      const src = el.getAttribute("data-lightbox");
      const cap = el.getAttribute("data-caption") || "";
      if (src) openLightbox(src, cap, -1);
    });
  });

  galleryGrid?.querySelectorAll("[data-gallery-index]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openGalleryPlate(Number(btn.getAttribute("data-gallery-index")));
    });
  });

  lightboxPrev?.addEventListener("click", () => {
    if (activeGalleryIndex >= 0) openGalleryPlate(activeGalleryIndex - 1);
  });
  lightboxNext?.addEventListener("click", () => {
    if (activeGalleryIndex >= 0) openGalleryPlate(activeGalleryIndex + 1);
  });
  lightboxClose?.addEventListener("click", closeLightbox);
  lightbox?.addEventListener("click", (e) => {
    if (e.target === lightbox) closeLightbox();
  });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeDlMenus();
      closeLightbox();
    } else if (activeGalleryIndex >= 0 && e.key === "ArrowLeft") {
      openGalleryPlate(activeGalleryIndex - 1);
    } else if (activeGalleryIndex >= 0 && e.key === "ArrowRight") {
      openGalleryPlate(activeGalleryIndex + 1);
    }
  });

  // =========================================================================
  // Right-Edge Vertical Drafting Ruler Scroll Progress & Active Section
  // =========================================================================
  const rulerNeedle = document.getElementById("rulerNeedle");
  const rulerPct = document.getElementById("rulerPct");
  const rulerLinks = Array.from(document.querySelectorAll(".ruler-link"));
  const sections = ["overview", "features", "interface", "ai", "gallery", "about"]
    .map((id) => document.getElementById(id))
    .filter(Boolean);

  function updateRuler() {
    const scrollY = window.scrollY || document.documentElement.scrollTop || 0;
    const maxScroll = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
    const ratio = Math.min(1, Math.max(0, scrollY / maxScroll));
    const pct = Math.round(ratio * 100);
    const trackH = rulerNeedle?.parentElement?.clientHeight || 150;
    if (rulerNeedle) rulerNeedle.style.top = `${Math.round(ratio * trackH)}px`;
    if (rulerPct) rulerPct.textContent = `${String(pct).padStart(3, "0")}%`;

    let activeId = sections[0]?.id || "overview";
    if (ratio >= 0.96 && sections.length) {
      activeId = sections[sections.length - 1].id;
    } else {
      const probeY = window.innerHeight * 0.38;
      for (const sec of sections) {
        if (sec.getBoundingClientRect().top <= probeY) activeId = sec.id;
      }
    }
    rulerLinks.forEach((link) => {
      link.classList.toggle("is-active", link.dataset.section === activeId);
    });
  }

  window.addEventListener("scroll", updateRuler, { passive: true });
  window.addEventListener("resize", updateRuler, { passive: true });
  updateRuler();
})();
