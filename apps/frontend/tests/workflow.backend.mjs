import { test, expect } from "@playwright/test";

test("public HTTP workflow against A’s isolated mock backend", async ({
  page,
}) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const initialList = page.waitForResponse((r) =>
    r.url().endsWith("/api/v1/documents"),
  );
  await page.goto("/");
  await expect(page.locator("#connectionInfo")).toContainText("mock");
  const list = await initialList;
  expect(list.status()).toBe(200);
  expect(await list.json()).toMatchObject({ items: [], ledger_revision: 0 });
  await expect(page.locator("#catalog")).toContainText("此快照没有有效文档");
  const id = "course-e";
  async function commit(day) {
    const receipt = page.waitForResponse(
      (r) => r.request().method() === "POST" && r.url().includes("/versions"),
    );
    if (day)
      await page
        .getByLabel("正文（UTF-8）")
        .fill("课程实验提交窗口为" + day + "。");
    else await page.getByLabel("撤销原因").fill("演示结束");
    await page.locator("dialog #submit").click();
    const data = await (await receipt).json();
    expect(data.mode).toBe("mock");
    expect(data.event.tx_id).toBeNull();
    await expect(page.locator("dialog")).toHaveCount(0);
    return data.event.revision;
  }
  async function query(revision, expected, latestRevision = revision) {
    await page.getByRole("link", { name: "智能问答" }).click();
    await page
      .getByLabel("问题", { exact: true })
      .fill("课程实验在哪一天提交？");
    let ref;
    for (let attempt = 0; attempt < 6; attempt++) {
      const done = page.waitForResponse((r) =>
        r.url().endsWith("/api/v1/query"),
      );
      await page.getByRole("button", { name: "提交问题" }).click();
      const data = await (await done).json();
      if (data.code === "DEPENDENCY_UNAVAILABLE" && attempt < 5) {
        await new Promise((resolve) => setTimeout(resolve, 300));
        continue;
      }
      expect(data.ledger_revision).toBe(revision);
      expect(data.answer).toBe(expected);
      ref = data.citations[0]?.ref;
      break;
    }
    if (expected) {
      await expect(page.locator("#answer h3")).toHaveText(expected);
      await page.getByRole("button", { name: /原快照复验/ }).click();
      await expect(page.locator(".checks")).toContainText("模拟复验");
      const verified = page.waitForResponse((r) =>
        r.url().endsWith("/api/v1/citations/verify"),
      );
      await page.getByRole("button", { name: "最新快照复验" }).click();
      const response = await verified;
      expect(response.status()).toBe(200);
      expect(response.request().postDataJSON()).toEqual({
        ref,
        ledger_revision: latestRevision,
      });
      expect(await response.json()).toMatchObject({
        ref,
        ledger_revision: latestRevision,
        mode: "mock",
        verdict: "mock",
      });
      await expect(page.locator(".checks")).toContainText(
        `最新 · R${latestRevision} · 模拟复验`,
      );
    } else await expect(page.locator("#answer")).toContainText("证据不足");
  }
  async function history() {
    await page.getByRole("link", { name: "知识库" }).click();
    await page
      .getByRole("row")
      .filter({ hasText: id })
      .getByRole("button", { name: "查看历史" })
      .click();
  }
  await page.locator("#new").click();
  await page.getByLabel("文档 ID", { exact: true }).fill(id);
  await page.getByLabel("标题", { exact: true }).fill("课程通知");
  const first = await commit("周五");
  await query(first, "周五");
  await history();
  await page.locator("#edit").click();
  const second = await commit("周日");
  await query(second, "周日");
  await page.getByLabel("历史修订号").fill(String(first));
  await page.getByRole("button", { name: "应用" }).click();
  await query(first, "周五", second);
  await page.locator("#latest").click();
  await history();
  await page.locator("#revoke").click();
  const third = await commit(null);
  await query(third, null);
  const emptyGraph = page.waitForResponse(
    (r) => new URL(r.url()).pathname === "/api/v1/knowledge-graph",
  );
  await page.getByRole("link", { name: "知识图谱" }).click();
  const graph = await emptyGraph;
  expect(graph.status()).toBe(200);
  expect(await graph.json()).toMatchObject({
    ledger_revision: third,
    nodes: [],
    edges: [],
    truncated: false,
  });
  await expect(page.locator("#map")).toContainText("没有关系");
  expect(errors).toEqual([]);
  console.log(
    "HTTP mock ledger revisions (publish/update/revoke)",
    first,
    second,
    third,
  );
});
