import { expect, test } from "@playwright/test";
import { createHash } from "node:crypto";
import { zipSync, strToU8 } from "fflate";

test.beforeEach(async ({ page }) => {
  await page.goto("/");
});

test("upload, edit and publish the final text, then update from Markdown", async ({ page }) => {
  await page.locator("#new").click();
  const file = page.locator("#documentFile");
  const body = page.locator("#editorContent");
  const text = "海棠研究院负责组织春季实习。\n".repeat(125);
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "上传文档" }).click();
  await (await chooser).setFiles({ name: "实习通知.txt", mimeType: "text/plain", buffer: Buffer.from(text) });
  await expect(body).toHaveValue(text);
  await expect(page.locator('[name="title"]')).toHaveValue("实习通知");
  await page.locator('dialog [name="id"]').fill("internships");
  await body.fill(text + "提交材料。");
  await page.locator("dialog #submit").click();
  await expect(page.locator("#history .event code")).toHaveText(
    createHash("sha256").update(text + "提交材料。").digest("hex"),
  );
  await page.locator("#edit").click();
  await file.setInputFiles({ name: "新政策.md", mimeType: "text/markdown", buffer: Buffer.from("# 更新\n周三提交") });
  await expect(body).toHaveValue("# 更新\n周三提交");
  await expect(page.locator('[name="title"]')).toHaveValue("实习通知");
  await page.locator("dialog #submit").click();
  await expect(page.locator("#history")).toContainText("更新 V2");
});

test("handle Word paragraphs, cancelled replacement and bad files safely on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 740 });
  await page.locator("#new").click();
  const xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' +
    '<w:p><w:r><w:t>第一段</w:t></w:r></w:p><w:p><w:r><w:t>第二段</w:t></w:r></w:p></w:body></w:document>';
  const file = page.locator("#documentFile");
  const body = page.locator("#editorContent");
  await file.setInputFiles({
    name: "通知.docx", mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    buffer: Buffer.from(zipSync({ "word/document.xml": strToU8(xml) })),
  });
  await expect(body).toHaveValue("第一段\n第二段");
  page.once("dialog", (d) => d.dismiss());
  await file.setInputFiles({ name: "draft.txt", mimeType: "text/plain", buffer: Buffer.from("other") });
  await expect(body).toHaveValue("第一段\n第二段");
  page.on("dialog", (d) => d.accept());
  for (const [value, error] of [[" ", "没有可提取"], ["x".repeat(1000001), "超过"]]) {
    await file.setInputFiles({ name: "bad.txt", mimeType: "text/plain", buffer: Buffer.from(value) });
    await expect(page.locator("#fileStatus")).toContainText(error);
    await expect(body).toHaveValue("第一段\n第二段");
  }
  expect(await page.locator("dialog").evaluate((el) => el.scrollWidth <= el.clientWidth)).toBeTruthy();
});

test("extract text from PDF locally", async ({ page, context }) => {
  const print = await context.newPage();
  await print.setContent("<p>TraceRAG course policy</p><p>材料由学生处审核</p>");
  const pdf = await print.pdf();
  await print.close();
  await page.locator("#new").click();
  await page.locator("#documentFile").setInputFiles({ name: "规定.pdf", mimeType: "application/pdf", buffer: pdf });
  await expect(page.locator("#fileStatus")).toContainText("已导入", { timeout: 15000 });
  await expect(page.locator("#editorContent")).toHaveValue(/TraceRAG course policy[\s\S]+学生处/);
});

test("graph waits for indexing without retrying permanent errors", async ({ page }) => {
  let calls = 0;
  await page.route("**/api/v1/**", async (route) => {
    if (!route.request().url().includes("/knowledge-graph"))
      return route.fulfill({ json: { mode: "fabric", ledger_revision: 0, items: [] } });
    calls++;
    if (calls === 1)
      return route.fulfill({ status: 503, json: { code: "DEPENDENCY_UNAVAILABLE", message: "Index view is building." } });
    if (calls === 3)
      return route.fulfill({ status: 503, json: { code: "DEPENDENCY_UNAVAILABLE", message: "Index build failed." } });
    return route.fulfill({ json: { ledger_revision: 1, nodes: [], edges: [] } });
  });
  await page.selectOption("#mode", "real");
  await page.getByRole("link", { name: "知识图谱" }).click();
  await expect(page.locator("#map")).toContainText("正在构建");
  await expect(page.locator("#map")).toContainText("没有关系");
  expect(calls).toBe(2);
  await page.getByRole("button", { name: "查询图谱" }).click();
  await expect(page.locator("#map [role=alert]")).toContainText("后端依赖");
  expect(calls).toBe(3);
});
