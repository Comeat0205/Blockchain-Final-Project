import { test, expect } from "@playwright/test";
import { createHash } from "node:crypto";

test("graph places subjects on the left regardless of node order and points at objects", async ({ page }) => {
  const nodes = ["周五", "课程实验提交窗口", "教务处"].map((label, i) => ({ node_id: String(i), label }));
  const edges = [["1", "时间为", "0"], ["2", "负责", "1"], ["1", "由其管理", "2"]]
    .map(([source_node_id, predicate, target_node_id]) => ({ source_node_id, predicate, target_node_id, evidence_refs: [] }));
  await page.route("**/api/v1/**", (route) => route.fulfill({
    json: { mode: "fabric", ledger_revision: 1, items: [], nodes, edges },
  }));
  await page.goto("/#graph");
  await page.selectOption("#mode", "real");
  const svg = page.locator(".network");
  await expect(svg.locator(".edge")).toHaveCount(3);
  for (let i = 0; i < edges.length; i++) {
    const path = svg.locator(`[data-edge="${i}"] path`);
    await expect(path).toHaveAttribute("marker-end", "url(#relation-arrow)");
    expect(await path.evaluate((p) => p.getPointAtLength(0).x < p.getPointAtLength(p.getTotalLength()).x)).toBeTruthy();
  }
  await page.getByLabel("关系谓词").fill("时间为");
  await expect(svg.locator(".edge")).toHaveCount(1);
  const subject = await svg.getByText("课程实验提交窗口").boundingBox();
  const object = await svg.getByText("周五").boundingBox();
  expect(subject.x + subject.width).toBeLessThan(object.x);
  await svg.getByText("时间为").click();
  await expect(page.locator("#proof")).toContainText("时间为");
});

test("demo navigation, historical answers, evidence, revoke and narrow viewport", async ({
  page,
}) => {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("/");
  await expect(page.locator("#ledger")).toHaveText("R2");
  await page.selectOption("#stage", "3");
  await expect(page.locator("#catalog")).toContainText("没有有效文档");
  await page.getByRole("link", { name: "知识图谱" }).click();
  await expect(page.locator("#map")).toContainText("没有关系");
  await page.getByLabel("历史修订号").fill("1");
  await page.getByRole("button", { name: "应用" }).click();
  await page.locator(".relations button").first().click();
  await expect(page.locator("#proof")).toContainText("course-notice:v1");
  await page.getByLabel("节点标签").fill("周日");
  await expect(page.locator("#map")).toContainText("没有关系");
  await expect(page.locator("#proof .evidence")).toHaveCount(0);
  await page.getByLabel("节点标签").fill("周五");
  await page.getByLabel("关系谓词").fill("不存在");
  await expect(page.locator(".relations button")).toHaveCount(0);
  await page.getByLabel("关系谓词").fill("提交");
  await expect(page.locator(".relations button")).toContainText(
    "课程实验 → 提交窗口 → 周五",
  );
  await page.getByRole("button", { name: "放大" }).click();
  await page.getByRole("link", { name: "智能问答" }).click();
  await page.getByLabel("问题", { exact: true }).fill("实验在哪天提交？");
  await page.getByRole("button", { name: "提交问题" }).click();
  await expect(page.locator("#answer h3")).toHaveText("周五");
  await page.getByRole("button", { name: /原快照复验/ }).click();
  await expect(page.locator(".checks")).toContainText("模拟复验");
  await page.getByRole("button", { name: "最新快照复验" }).click();
  await expect(page.locator(".checks")).toContainText("R3 · 引用未通过");
  await page.locator("#latest").click();
  await page.getByLabel("问题", { exact: true }).fill("实验在哪天提交？");
  await page.getByRole("button", { name: "提交问题" }).click();
  await expect(page.locator("#answer")).toContainText("证据不足");
  await page.setViewportSize({ width: 375, height: 760 });
  await page.reload();
  await expect(page.locator("h1")).toHaveText("智能问答");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  expect(errors).toEqual([]);
});
test("create, update and revoke through the editor", async ({ page }) => {
  await page.goto("/");
  await page.locator("#new").click();
  await page.getByLabel("文档 ID", { exact: true }).fill("ui-test");
  await page.getByLabel("标题", { exact: true }).fill("界面测试");
  await page.getByLabel("正文（UTF-8）").fill("样本文本");
  await page.locator("dialog #submit").click();
  await expect(page.locator("#history")).toContainText("发布 V1");
  await expect(page.locator("#history .event code")).toHaveText(
    createHash("sha256").update("样本文本").digest("hex"),
  );
  await page.locator("#edit").click();
  await page.getByLabel("正文（UTF-8）").fill("更新文本");
  await page.locator("dialog #submit").click();
  await expect(page.locator("#history")).toContainText("更新 V2");
  await page.locator("#revoke").click();
  await page.getByLabel("撤销原因").fill("已过期");
  await page.locator("dialog #submit").click();
  await expect(page.locator("#history")).toContainText("撤销 V2");
  await expect(page.locator("#catalog")).not.toContainText("ui-test");
});
test("unknown commit retries exact request after refresh", async ({ page }) => {
  const sent = [];
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    if (req.url().endsWith("/versions")) {
      sent.push([req.url(), req.postData()]);
      if (sent.length === 1) return route.abort("failed");
      return route.fulfill({
        json: {
          mode: "fabric",
          event: { kind: "publish", revision: 8, tx_id: "test-receipt" },
        },
      });
    }
    return req.url().endsWith("/health")
      ? route.fulfill({ json: { mode: "fabric", status: "ready" } })
      : route.fulfill({
          status: 404,
          json: { code: "NOT_FOUND", message: "missing" },
        });
  });
  await page.goto("/");
  await page.selectOption("#mode", "real");
  await expect(page.locator("#catalog")).toContainText("接口待接入");
  await page.locator("#new").click();
  await page.getByLabel("文档 ID", { exact: true }).fill("retry-test");
  await page.getByLabel("标题", { exact: true }).fill("重试");
  await page.getByLabel("正文（UTF-8）").fill("原始正文");
  await page.locator("dialog #submit").click();
  await expect(page.locator("#feedback")).toContainText("已保留操作 ID");
  await page.reload();
  await page.locator("#new").click();
  await page.getByRole("button", { name: "重试原请求" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(sent).toHaveLength(2);
  expect(sent[1]).toEqual(sent[0]);
});
test("slow graph discarded, truncation and verified response visible", async ({
  page,
}) => {
  let finish;
  const held = new Promise((resolve) => (finish = resolve));
  const ref = {
    chunk_id: "sample",
    key: { doc_id: "sample", version: 1 },
    start_byte: 0,
    end_byte: 1,
    chunk_hash: "test",
  };
  let first = true;
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("knowledge-graph")) {
      if (first) {
        first = false;
        await held;
        return route.fulfill({
          json: { ledger_revision: 1, nodes: [], edges: [], truncated: false },
        });
      }
      return route.fulfill({
        json: {
          ledger_revision: 2,
          nodes: [
            { node_id: "a", label: "A" },
            { node_id: "b", label: "B" },
          ],
          edges: [
            {
              edge_id: "e",
              source_node_id: "a",
              target_node_id: "b",
              predicate: "关联",
              evidence_refs: [ref],
            },
          ],
          truncated: true,
        },
      });
    }
    if (path.endsWith("verify"))
      return route.fulfill({
        json: {
          mode: "fabric",
          ledger_revision: 2,
          verdict: "verified",
          reason: null,
        },
      });
    return route.fulfill({
      json: { mode: "fabric", items: [], ledger_revision: 2 },
    });
  });
  await page.goto("/#graph");
  await page.selectOption("#mode", "real");
  await expect.poll(() => first).toBe(false);
  await expect(page.locator("#map")).toContainText("正在加载");
  await page.getByRole("button", { name: "查询图谱" }).click();
  await expect(page.locator("#map")).toContainText("已截断");
  finish();
  await page.locator(".relations button").click();
  await page.getByRole("button", { name: /原快照复验/ }).click();
  await expect(page.locator("#proof")).toContainText("完整性已验证");
});
