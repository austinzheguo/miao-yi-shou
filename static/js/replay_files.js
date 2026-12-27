/* Archive actions always capture the clicked row, including its view, before awaiting. */
const ReplayFiles = (() => {
  async function request(path, method="GET") {
    const res = await fetch("/api/paipu/" + path, {method, cache:"no-store"});
    const data = await res.json().catch(() => null);
    if (!res.ok || !data || !(data.ok || data.format)) {
      throw new Error(data?.detail || "本机服务未确认操作，请刷新后重试。");
    }
    return data;
  }

  async function remove(id) {
    try {
      const key = encodeURIComponent(id);
      const info = await request("impact/" + key);
      if (!confirm("将「" + info.label + "」移至回收站？\n关联错题 " + info.mistakes +
          " 手，已有复习进度 " + info.reviewed + " 手，固定训练 " + info.groups + " 组 / " +
          info.cards + " 题。\n依赖这份原谱的练习可能暂停，恢复后可继续。原文件与记录均保留。")) return;
      await request(key + "?expected=" + encodeURIComponent(info.digest), "DELETE");
      ++libraryGeneration;
      paipuLibEntries = paipuLibEntries.filter(e => e.id !== id);
      if (typeof SequenceReview !== "undefined") SequenceReview.removed(id);
      if (paipuLibExpandedId === id) paipuLibExpandedId = null;
      renderPaipuLibrary();
      showToast("已移至回收站，可随时恢复");
      await refreshPaipuLibrary();
    } catch (e) {
      showToast("未能确认移除：" + e.message);
    }
  }

  async function trash(section=paipuLibFilter) {
    try {
      const data = await request("trash");
      data.entries=data.entries.filter(e=>e.section===section);
      const dialog = document.createElement("dialog");
      dialog.style.cssText = "max-width:min(480px,90vw);max-height:75vh;background:#122b28;color:white;border:1px solid #72978e;border-radius:12px";
      dialog.innerHTML = '<button class="pl-mini-btn" style="float:right">关闭</button><h3>回收站</h3>';
      dialog.querySelector("button").onclick = () => dialog.close();
      dialog.onclose = () => dialog.remove();
      const status = document.createElement("p");
      status.setAttribute("role", "status");
      status.textContent = data.entries.length ? "恢复原谱、原编号和关联进度" : "回收站为空";
      dialog.append(status);
      for (const e of data.entries.sort((a,b) => b.at - a.at)) {
        const line = document.createElement("p");
        line.textContent = e.label + " ";
        const btn = document.createElement("button");
        btn.textContent = "恢复";
        btn.className = "pl-mini-btn green";
        btn.onclick = async () => {
          btn.disabled = true;
          try {
            await request("restore/" + encodeURIComponent(e.id), "POST");
            line.remove();
            status.textContent = "已恢复 " + e.label;
            if(section!=="puzzle")setPaipuLibFilter(section);
            await refreshPaipuLibrary();
          } catch (error) {
            status.textContent = error.message;
            btn.disabled = false;
          }
        };
        line.append(btn);
        dialog.append(line);
      }
      document.body.append(dialog);
      dialog.showModal();
    } catch (e) { showToast(e.message); }
  }

  async function download(id, seat, mode) {
    if (mode === "full" && !confirm("完整备份含原谱，可能包含身份、链接、暗牌及牌山。仅供本人保存和导入，公开分享请选择脱敏摘要。")) return;
    try {
      const doc = await request("export/" + encodeURIComponent(id) + "?mode=" + mode + "&seat=" + seat);
      const url = URL.createObjectURL(new Blob([JSON.stringify(doc)], {type:"application/json"}));
      const link = document.createElement("a");
      link.href = url;
      link.download = (mode === "full" ? "整场备份" : "脱敏公开动作") + "-" + Date.now() + ".json";
      document.body.append(link);
      try { link.click(); }
      finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 30000); }
      showToast(mode === "full" ? "已请求下载完整牌谱" : "仅含公开动作摘要，不能重导评分");
    } catch (e) { showToast("导出失败：" + e.message); }
  }
  return {remove, trash, download};
})();
