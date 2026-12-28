const maxLength = 1_000_000;
const maxBytes = 10 * 1024 * 1024;
class DocumentError extends Error {}

function readText(data) {
  const encoding = data[0] === 255 && data[1] === 254 ? "utf-16le"
    : data[0] === 254 && data[1] === 255 ? "utf-16be" : "utf-8";
  let text;
  try {
    text = new TextDecoder(encoding, { fatal: true }).decode(data);
  } catch {
    throw new DocumentError("文件编码无法识别，请另存为 UTF-8 后上传。");
  }
  if (text.includes("\0")) throw new DocumentError("请上传纯文本文件。");
  return text;
}

async function readWord(data) {
  const { unzipSync } = await import("fflate");
  // Only the main document is needed. Ignore media, macros and linked files.
  const files = unzipSync(data, {
    filter(entry) {
      if (entry.name !== "word/document.xml") return false;
      if (entry.originalSize > 20 * 1024 * 1024)
        throw new DocumentError("Word 正文过大，请拆分文档后上传。");
      return true;
    },
  });
  const xml = readText(files["word/document.xml"]);
  if (xml.includes("<!DOCTYPE")) throw new DocumentError("不支持该文档结构。");
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  if (doc.querySelector("parsererror") || doc.documentElement.localName !== "document")
    throw new DocumentError("Word 文档解析失败，请重新另存为 DOCX。");
  const parts = [];
  const ns = doc.documentElement.namespaceURI;
  for (const node of doc.getElementsByTagNameNS(ns, "*")) {
    switch (node.localName) {
      case "p": if (parts.length) parts.push("\n"); break;
      case "t": parts.push(node.textContent); break;
      case "tab": parts.push("\t"); break;
      case "br": case "cr": parts.push("\n"); break;
    }
  }
  return parts.join("");
}

async function readPdf(data, progress) {
  const pdf = await import("pdfjs-dist");
  const worker = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
  pdf.GlobalWorkerOptions.workerSrc = worker.default;
  const task = pdf.getDocument({
    data,
    cMapUrl: new URL(import.meta.env.DEV ? "/node_modules/pdfjs-dist/cmaps/" : "./pdf-cmaps/", document.baseURI).href,
    cMapPacked: true, useWorkerFetch: true, useWasm: false, disableFontFace: true,
  });
  try {
    const doc = await task.promise;
    let text = "", skipped = 0;
    for (let n = 1; n <= doc.numPages; n++) {
      progress(`正在读取第 ${n} / ${doc.numPages} 页…`);
      const page = await doc.getPage(n);
      const { items } = await page.getTextContent();
      const part = items.map((item) => item.str + (item.hasEOL ? "\n" : "")).join("").trim();
      if (part) text += (text ? "\n\n" : "") + part;
      else skipped++;
      page.cleanup();
      if (text.length > maxLength) break;
    }
    return { text, skipped };
  } catch (err) {
    if (err.name === "PasswordException")
      throw new DocumentError("PDF 已加密，请先解除密码保护。");
    throw err;
  } finally {
    await task.destroy();
  }
}

async function extract(file, progress) {
  if (!file.size) throw new DocumentError("文件为空，请重新选择。");
  if (file.size > maxBytes) throw new DocumentError("文件超过 10 MB，请拆分后上传。");
  const data = new Uint8Array(await file.arrayBuffer());
  let result;
  if (/\.pdf$/i.test(file.name)) result = await readPdf(data, progress);
  else if (/\.docx$/i.test(file.name)) result = { text: await readWord(data) };
  else if (/\.(txt|md|markdown)$/i.test(file.name)) result = { text: readText(data) };
  else throw new DocumentError("不支持此格式，请选择 TXT、Markdown、DOCX 或 PDF。");
  result.text = result.text.replace(/\r\n?/g, "\n");
  if (!result.text.trim())
    throw new DocumentError("没有可提取的文字。扫描件请先进行 OCR 文字识别。");
  if (result.text.length > maxLength)
    throw new DocumentError("正文超过 100 万字符，请拆分后上传。");
  return result;
}

export function bindDocumentInput(form) {
  const { content, title, documentFile } = form.elements;
  const count = form.querySelector("#charCount");
  const updateCount = () => {
    count.textContent = content.value.length.toLocaleString("zh-CN") + " 字符";
    content.setCustomValidity(content.value && !content.value.trim() ? "请输入正文。" : "");
  };
  content.oninput = updateCount;
  updateCount();
  if (!documentFile) return; // Retrying an unconfirmed transaction.
  const upload = form.querySelector("#upload");
  const submit = form.querySelector("#submit");
  const status = form.querySelector("#fileStatus");
  const progress = (message) => { status.textContent = message; };
  let autoTitle = "";
  upload.onclick = () => documentFile.click();
  documentFile.onchange = async () => {
    const file = documentFile.files[0];
    documentFile.value = "";
    if (!file) return;
    if (content.value && !confirm("上传后将替换当前正文，是否继续？")) return;
    upload.disabled = submit.disabled = content.readOnly = true;
    status.classList.remove("notice");
    progress("正在读取文档…");
    try {
      const { text, skipped } = await extract(file, progress);
      if (!form.isConnected) return;
      if (!title.value.trim() || title.value === autoTitle) {
        autoTitle = file.name.replace(/\.[^.]+$/, "").slice(0, title.maxLength);
        title.value = autoTitle;
      }
      content.value = text;
      content.scrollTop = 0;
      updateCount();
      const warning = skipped ? `有 ${skipped} 页未提取到文字。` : "";
      progress(`已导入「${file.name}」。${warning}请核对正文，存证以提交的文字为准。`);
    } catch (err) {
      status.classList.add("notice");
      progress(err instanceof DocumentError ? err.message : "读取失败，请检查文件是否损坏，或手动输入正文。");
    } finally {
      upload.disabled = submit.disabled = content.readOnly = false;
    }
  };
}
