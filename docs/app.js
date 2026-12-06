(function () {
  // 1. Dark/Light Theme Toggle
  const root = document.documentElement;
  const themeBtn = document.getElementById("themeToggle");
  const saved = localStorage.getItem("site-theme");
  if (saved === "dark") root.setAttribute("data-theme", "dark");
  function syncBtn() {
    if (!themeBtn) return;
    const isDark = root.getAttribute("data-theme") === "dark";
    themeBtn.textContent = isDark ? "Light" : "Dark";
  }
  syncBtn();
  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      if (next === "dark") root.setAttribute("data-theme", "dark");
      else root.removeAttribute("data-theme");
      localStorage.setItem("site-theme", next);
      syncBtn();
    });
  }

  // 2. Live Search & Category Filter
  const searchInput = document.getElementById("postSearch");
  const filterBtns = document.querySelectorAll(".pill-btn[data-cat]");
  const cards = document.querySelectorAll("#postGrid .card");
  let activeCat = "all";

  function applyFilters() {
    const q = (searchInput ? searchInput.value : "").trim().toLowerCase();
    let visible = 0;
    cards.forEach(function (card) {
      const cat = (card.getAttribute("data-cat") || "").toLowerCase();
      const text = card.textContent.toLowerCase();
      const matchCat = activeCat === "all" || cat === activeCat;
      const matchText = !q || text.includes(q);
      const show = matchCat && matchText;
      card.style.display = show ? "flex" : "none";
      if (show) visible++;
    });
    const emptyEl = document.getElementById("noResults");
    if (emptyEl) emptyEl.style.display = visible === 0 ? "block" : "none";
  }

  if (searchInput) searchInput.addEventListener("input", applyFilters);
  filterBtns.forEach(function (btn) {
    btn.addEventListener("click", function () {
      filterBtns.forEach(function (b) { b.classList.remove("active"); });
      btn.classList.add("active");
      activeCat = btn.getAttribute("data-cat") || "all";
      applyFilters();
    });
  });

  // 3. Reading Progress Bar & Back to Top
  const progressBar = document.getElementById("readProgress");
  const topBtn = document.getElementById("backToTop");
  window.addEventListener("scroll", function () {
    const y = window.scrollY;
    if (topBtn) topBtn.style.display = y > 280 ? "block" : "none";
    if (progressBar) {
      const h = document.documentElement.scrollHeight - window.innerHeight;
      progressBar.style.width = h > 0 ? Math.min(100, (y / h) * 100) + "%" : "0%";
    }
  });
  if (topBtn) {
    topBtn.addEventListener("click", function () {
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  }

  // 4. Share Link & Copy Code Buttons
  const shareBtn = document.getElementById("shareLinkBtn");
  if (shareBtn) {
    shareBtn.addEventListener("click", function () {
      if (navigator.clipboard) {
        navigator.clipboard.writeText(window.location.href);
        shareBtn.textContent = "Link Copied!";
        setTimeout(function () { shareBtn.textContent = "Copy Link"; }, 1800);
      }
    });
  }
  document.querySelectorAll(".copy-code-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const code = btn.parentElement.querySelector("code");
      if (code && navigator.clipboard) {
        navigator.clipboard.writeText(code.textContent);
        btn.textContent = "Copied!";
        setTimeout(function () { btn.textContent = "Copy"; }, 1800);
      }
    });
  });

  // 5. Newsletter Box Feedback
  const subForm = document.getElementById("subscribeForm");
  if (subForm) {
    subForm.addEventListener("submit", function (e) {
      e.preventDefault();
      const msg = document.getElementById("subscribeMsg");
      if (msg) msg.textContent = "Thanks! Weekly updates are available via RSS or bookmarking this page.";
      subForm.reset();
    });
  }
})();
