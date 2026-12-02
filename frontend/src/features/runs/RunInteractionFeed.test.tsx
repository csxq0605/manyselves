import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";

import { RunInteractionFeed } from "./RunInteractionFeed";
import type { WorkflowApi, WorkflowRunFeedApi } from "./workflow-api";

it("shows which item needs input and submits its scoped request id", async () => {
  const api = {
    listRuns: vi.fn(async () => ({ runs: [{
      run: { runId: "batch-1", workflowId: "inventory", status: "waiting", active: false },
      state: {}, waitingInput: [{
        title: "补录铭牌", input_id: "scoped-request",
        path: [{ kind: "map", action_id: "inspect", item_key: "M-12" }],
        schema: { type: "object", properties: { serial: { type: "string", title: "序列号" } } },
      }],
    }] })),
    provideInput: vi.fn(async () => ({})),
  } as unknown as WorkflowApi & WorkflowRunFeedApi;
  render(<QueryClientProvider client={new QueryClient()}>
    <RunInteractionFeed api={api} conversationId="owner-1" projectId="test" />
  </QueryClientProvider>);
  await userEvent.click(await screen.findByRole("button", { name: "处理运行（1）" }));
  expect(screen.getByText("对象 M-12")).toBeVisible();
  await userEvent.type(screen.getByLabelText("序列号"), "123");
  await userEvent.click(screen.getByRole("button", { name: "提交并继续原运行" }));
  expect(api.provideInput).toHaveBeenCalledWith(
    "batch-1", { inputId: "scoped-request", values: { serial: "123" } }, expect.any(String),
  );
});

it("keeps only a compact latest status in chat and loads cost on demand", async () => {
  const api = {
    listRuns: vi.fn(async () => ({ runs: [{
      run: { runId: "finished-1", workflowId: "full-report", status: "completed", active: false },
      state: {}, waitingInput: [],
    }, {
      run: { runId: "old-finished", workflowId: "extract-template-skills", status: "completed", active: false },
      state: {}, waitingInput: [],
    }, {
      run: { runId: "old-failed", workflowId: "triage-writing-lessons", status: "failed", active: false },
      state: {}, waitingInput: [],
    }] })),
    cost: vi.fn(async () => ({ runId: "finished-1", usage: {
      totals: { total_tokens: 123456, provider_attempts: 8 },
      pricing_summary: "MiMo 成本换算：Token Plan Lite 月付折算 ¥1.20",
    } })),
    outputs: vi.fn(async () => ({ runId: "finished-1", outputs: [
      { id: "report", path: "Work/runs/finished-1/delivery/report.docx", exists: true },
    ] })),
  } as unknown as WorkflowApi & WorkflowRunFeedApi;
  const view = () => <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <RunInteractionFeed api={api} conversationId="owner-1" projectId="test" />
  </QueryClientProvider>;
  const first = render(view());
  expect(await screen.findByText("配电安全报告已完成")).toBeVisible();
  expect(screen.queryByText(/Token Plan Lite/)).not.toBeInTheDocument();
  expect(screen.queryByText("old-finished")).not.toBeInTheDocument();
  expect(screen.queryByText(/old-failed/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /处理运行/ })).not.toBeInTheDocument();
  expect(screen.queryByText(/更早完成的运行/)).not.toBeInTheDocument();
  expect(api.cost).not.toHaveBeenCalled();
  expect(api.outputs).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "查看本次运行详情与成本" }));
  expect(screen.getByRole("dialog", { name: "运行详情与成本" })).toBeVisible();
  expect(await screen.findByText(/Token Plan Lite/)).toBeVisible();
  await userEvent.click(await screen.findByText("本次运行记录的输出路径"));
  expect(await screen.findByText("Work/runs/finished-1/delivery/report.docx")).toBeVisible();
  expect(screen.queryByRole("button", { name: "恢复原报告" })).not.toBeInTheDocument();
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "查看本次运行详情与成本" })).toHaveFocus();
  first.unmount();
  render(view());
  expect(await screen.findByText("配电安全报告已完成")).toBeVisible();
  expect(api.listRuns).toHaveBeenCalledWith("owner-1");
});

it("offers recovery for the current failed run and reports a failed resume", async () => {
  const api = {
    listRuns: vi.fn(async () => ({ runs: [{
      run: { runId: "interrupted", workflowId: "full-report", status: "failed", active: false },
      state: { error: "原始失败原因" }, waitingInput: [],
    }] })),
    resume: vi.fn(async () => { throw new Error("服务暂时不可用"); }),
  } as unknown as WorkflowApi & WorkflowRunFeedApi;
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <RunInteractionFeed api={api} conversationId="owner-1" projectId="test" />
  </QueryClientProvider>);
  expect(await screen.findByRole("button", { name: "处理运行（1）" })).toBeVisible();
  expect(screen.queryByText("原始失败原因")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "处理运行（1）" }));
  expect(screen.getByText("原始失败原因")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "恢复原报告" }));
  await waitFor(() => expect(screen.getByText("恢复失败：服务暂时不可用")).toBeVisible());
  expect(api.resume).toHaveBeenCalledWith("interrupted", expect.any(String), false);
});

it("stops the active run from the chat status bar after confirmation", async () => {
  let active = true;
  const api = {
    listRuns: vi.fn(async () => ({ runs: [{
      run: { runId: "looping", workflowId: "full-report", status: active ? "running" : "failed", active },
      state: active ? {} : { error: "run cancelled by user" }, waitingInput: [],
    }] })),
    cancel: vi.fn(async () => {
      active = false;
      return { run: { runId: "looping", workflowId: "full-report", status: "failed", active: false }, state: {}, waitingInput: [] };
    }),
  } as unknown as WorkflowApi & WorkflowRunFeedApi;
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <RunInteractionFeed api={api} conversationId="owner-1" projectId="test" />
  </QueryClientProvider>);
  const stop = await screen.findByRole("button", { name: "停止运行" });
  await userEvent.click(stop);
  expect(api.cancel).not.toHaveBeenCalled();
  await userEvent.click(stop);
  await waitFor(() => expect(api.cancel).toHaveBeenCalledWith("looping"));
  await waitFor(() => expect(screen.queryByRole("button", { name: "停止运行" })).not.toBeInTheDocument());
  confirm.mockRestore();
});
