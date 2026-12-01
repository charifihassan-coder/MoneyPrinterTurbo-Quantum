({ page, style, icon }) => {
  // 保留编辑控件的右键操作，页面其余位置不显示浏览器菜单。
  document.addEventListener("contextmenu", (event) => {
    const target = event.composedPath()[0];
    const textInput = target instanceof HTMLInputElement &&
      ["text", "search", "tel", "url", "email", "password", "number"].includes(target.type);
    if (!textInput && !(target instanceof HTMLTextAreaElement) && !target?.isContentEditable) {
      event.preventDefault();
    }
  }, { capture: true });

  if (location.protocol !== "http:" || location.hostname !== "127.0.0.1") {
    return;
  }

  let cover;
  let status;
  let englishStatus;
  const observer = new MutationObserver(update);
  const timeout = setTimeout(showRetry, 45_000);
  observer.observe(document, { childList: true, subtree: true });
  update();

  const lang = (navigator.language || "en").toLowerCase();
  const copy = lang.startsWith("fr")
    ? {
        loading: "Chargement de l'espace vidéo…",
        sub: "Initialisation du moteur local…",
        slow: "Le démarrage prend plus de temps que prévu. Vous pouvez patienter ou recharger.",
        reload: "Recharger",
      }
    : lang.startsWith("zh")
      ? {
          loading: "正在加载工作台…",
          sub: "Loading your workspace…",
          slow: "工作台加载时间较长，可以继续等待或重试。",
          reload: "重新加载 / Reload",
        }
      : {
          loading: "Loading your workspace…",
          sub: "Starting local video engine…",
          slow: "Loading is taking longer than expected. You can wait or reload.",
          reload: "Reload",
        };

  function update() {
    if (!document.body) {
      return;
    }
    if (!cover) {
      const template = document.createElement("template");
      template.innerHTML = page;
      const content = template.content.querySelector("main");
      content.querySelector("img").src = icon;
      status = content.querySelector("#status");
      status.textContent = copy.loading;
      englishStatus = content.querySelector("#status-en");
      englishStatus.textContent = copy.sub;

      cover = document.createElement("div");
      const shadow = cover.attachShadow({ mode: "open" });
      const stylesheet = document.createElement("style");
      stylesheet.textContent = style;
      shadow.append(stylesheet, content);
      document.body.append(cover);
    }
    if (document.querySelector('#mpt-desktop-ready, [data-testid="stException"]')) {
      observer.disconnect();
      // 给底下的界面一次绘制机会，再移除遮罩。
      requestAnimationFrame(() => requestAnimationFrame(finish));
    }
  }

  function showRetry() {
    if (!status) {
      return;
    }
    status.textContent = copy.slow;
    englishStatus.textContent = copy.sub;
    const retry = document.createElement("button");
    retry.type = "button";
    retry.textContent = copy.reload;
    retry.addEventListener("click", () => location.reload());
    status.parentElement.after(retry);
  }

  function finish() {
    clearTimeout(timeout);
    observer.disconnect();
    cover?.remove();
  }
}
