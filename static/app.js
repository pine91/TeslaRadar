"use strict";

const byId = (id) => document.getElementById(id);
const dollars = new Intl.NumberFormat("en-US", {style: "currency", currency: "USD"});
const timestamp = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "America/New_York", month: "short", day: "numeric",
  hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});
const buttons = [...document.querySelectorAll("[data-mode]")];
const metrics = {revenue: "매출", net_income: "순이익", cash: "현금 및 현금성 자산", assets: "총자산"};
let activeRequest;
let currentQuote;

function node(tag, content) {
  const element = document.createElement(tag);
  if (content !== undefined) element.textContent = content;
  return element;
}

function sourceLink(title, url) {
  if (!url) return node("span", title);
  const link = node("a", title);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function drawChart() {
  const canvas = byId("chart");
  const {width, height} = canvas.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  if (!currentQuote || width < 70) return;

  const {target, as_of: end, observations} = currentQuote;
  const startMs = Date.parse(target);
  const span = Date.parse(end) - startMs;
  const prices = observations.map((item) => item.price);
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  const padding = Math.max((high - low) * .15, .05);
  const x = (time) => 54 + (width - 62) * (Date.parse(time) - startMs) / span;
  const y = (price) => 12 + (height - 24) * (high + padding - price) / (high - low + 2 * padding);

  ctx.font = "11px system-ui";
  ctx.textBaseline = "middle";
  for (const tick of new Set([low, (low + high) / 2, high])) {
    ctx.fillStyle = "#a9b9ac";
    ctx.fillText(dollars.format(tick), 0, y(tick), 50);
    ctx.strokeStyle = "#344138";
    ctx.beginPath();
    ctx.moveTo(54, y(tick));
    ctx.lineTo(width - 8, y(tick));
    ctx.stroke();
  }

  ctx.strokeStyle = "#b8f68f";
  ctx.fillStyle = "#b8f68f";
  ctx.lineWidth = 2;
  for (const [index, observation] of observations.entries()) {
    const previous = observations[index - 1];
    const px = x(observation.time);
    const py = y(observation.price);
    if (previous && Date.parse(observation.time) - Date.parse(previous.time) === 3600000) {
      ctx.beginPath();
      ctx.moveTo(x(previous.time), y(previous.price));
      ctx.lineTo(px, py);
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.arc(px, py, 3, 0, 2 * Math.PI);
    ctx.fill();
  }
}

function render(result) {
  const {mode, engine, status, market, filing, news, report, evidence, failures} = result;
  const messages = [mode === "demo" ? "샘플 모드 · 모든 가격·뉴스·공시 자료는 시연용입니다." :
    "라이브 모드 · 가격 시각은 뉴욕 현지시간(ET)입니다."];
  if (status === "partial") messages.push("일부 데이터만 확인했습니다.");
  if (status === "unavailable") messages.push("자료를 확인할 수 없습니다.");
  for (const [name, reason] of Object.entries(failures)) messages.push(name + " · " + reason);
  byId("status").textContent = messages.join("  /  ");
  byId("engine").textContent = ({openai: "OpenAI", local: "로컬 모델", rules: "규칙 기반"})[engine];

  currentQuote = market;
  byId("quote").textContent = market ? dollars.format(market.close) : "—";
  byId("quote-time").textContent = market ? timestamp.format(new Date(market.as_of)) + " ET" : "";
  const change = byId("change");
  const pct = market?.change_pct;
  change.textContent = pct == null ? "수익률 확인 불가" : (pct > 0 ? "+" : "") + pct.toFixed(2) + "%";
  change.className = pct > 0 ? "gain" : pct < 0 ? "loss" : "";
  const windowText = byId("window");
  windowText.replaceChildren();
  if (market) {
    windowText.append(timestamp.format(new Date(market.target)) + " ~ " +
      timestamp.format(new Date(market.as_of)) + " ET", " · ",
      sourceLink(mode === "demo" ? "샘플 가격" : "Yahoo Finance", market.source));
  }
  byId("observations").hidden = !market;
  byId("prices").replaceChildren(...(market?.observations || []).map(({time, price}) =>
    node("li", timestamp.format(new Date(time)) + " ET · " + dollars.format(price))));
  drawChart();

  byId("insights").replaceChildren(...report.map(({text, citations}) => {
    const row = node("li", text);
    const refs = node("span");
    refs.className = "citations";
    for (const key of citations) refs.append(sourceLink("[" + key + "]", evidence[key].url));
    row.append(refs);
    return row;
  }));
  if (!report.length) byId("insights").append(node("li", "분석에 사용할 근거가 없습니다."));

  for (const category of ["economy", "policy"]) {
    const rows = news.filter((item) => item.category === category).map((item) => {
      const row = node("li");
      row.append(sourceLink(item.title, item.url), node("small", [item.source, item.published].filter(Boolean).join(" · ")));
      return row;
    });
    byId(category).replaceChildren(...(rows.length ? rows : [node("li", "자료를 확인할 수 없습니다.")]));
  }

  byId("filing-date").textContent = filing ? filing.form + " · " + filing.filed + " 제출" : "";
  byId("filing-link").replaceChildren(filing ? sourceLink("공시 기준일 " + filing.period, filing.url) :
    node("span", "공시를 확인할 수 없습니다."));
  byId("metrics").replaceChildren(...Object.entries(metrics).map(([key, label]) => {
    const data = filing?.metrics[key];
    const item = node("div");
    const value = node("dd", data ? (data.value / 1e9).toLocaleString("ko-KR", {maximumFractionDigits: 2}) + "십억 달러" : "—");
    if (data) value.append(node("small", [data.start, data.end].filter(Boolean).join(" ~ ")));
    item.append(node("dt", label), value);
    return item;
  }));
}

async function load(mode) {
  activeRequest?.abort();
  const controller = new AbortController();
  activeRequest = controller;
  for (const button of buttons) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
  document.querySelector(".grid").hidden = true;
  byId("status").textContent = "자료를 불러오는 중입니다.";
  try {
    const response = await fetch("/api/v1/analysis?mode=" + mode, {signal: controller.signal});
    const result = await response.json();
    if (controller.signal.aborted) return;
    if (!response.ok && result.status !== "unavailable") throw new Error("조회 실패");
    document.querySelector(".grid").hidden = false;
    render(result);
  } catch (error) {
    if (!controller.signal.aborted) byId("status").textContent = "분석을 불러오지 못했습니다. 모드를 다시 선택해 주세요.";
  }
}

for (const button of buttons) button.addEventListener("click", () => load(button.dataset.mode));
window.addEventListener("resize", drawChart);
load("demo");

byId("research-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const status = byId("research-status");
  const results = byId("research-results");
  const button = event.submitter;
  button.disabled = true;
  status.textContent = "문단을 검색하고 있습니다.";
  results.replaceChildren();
  try {
    const response = await fetch("/api/v1/research", {
      method: "POST",
      headers: {"Content-Type": "application/json", "Authorization": "Bearer " + byId("research-token").value},
      body: JSON.stringify({question: byId("research-question").value, include_live: byId("research-live").checked}),
    });
    if (!response.ok) {
      status.textContent = ({
        401: "액세스 토큰을 확인해 주세요.",
        422: "질문은 3~500자로 입력해 주세요.",
        503: "원문 검색에는 PostgreSQL 설정이 필요합니다.",
      })[response.status] || "검색을 완료하지 못했습니다.";
      return;
    }
    const data = await response.json();
    const engine = ({openai: "OpenAI", local: "로컬 모델", extractive: "원문 발췌"})[data.engine];
    status.textContent = data.status === "no_evidence" ? "질문과 일치하는 원문을 찾지 못했습니다." :
      [engine, data.telemetry.retrieval_ms + "ms 검색", ...Object.values(data.failures)].join(" · ");
    for (const item of data.report) {
      const row = node("li", item.text);
      for (const key of item.citations) {
        const evidence = data.evidence[key];
        const title = [evidence.title, evidence.section, evidence.passage && "문단 " + evidence.passage]
          .filter(Boolean).join(" · ");
        const detail = node("small");
        detail.append(sourceLink(title, evidence.url));
        if (evidence.excerpt && data.engine !== "extractive") detail.append(node("span", " · " + evidence.excerpt));
        row.append(detail);
      }
      results.append(row);
    }
  } catch {
    status.textContent = "서버에 연결하지 못했습니다.";
  } finally {
    button.disabled = false;
  }
});
