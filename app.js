const form = document.querySelector("#projectForm");
const sampleButton = document.querySelector("#loadSample");
const printButton = document.querySelector("#printReport");
const saveButton = document.querySelector("#saveProject");
const serverReportButton = document.querySelector("#serverReport");
const projectPicker = document.querySelector("#projectPicker");
const fileUpload = document.querySelector("#fileUpload");
const backendStatus = document.querySelector("#backendStatus");
const backendNote = document.querySelector("#backendNote");
const API_BASE = window.location.protocol === "file:" ? "http://127.0.0.1:8787" : "";
let backendOnline = false;

const formatMoney = (value) => {
  const abs = Math.abs(value);
  const sign = value < 0 ? "-" : "";
  return `${sign}${abs.toLocaleString("zh-CN", { maximumFractionDigits: 0 })} 万`;
};

const clamp = (value, min, max) => Math.max(min, Math.min(max, value));

function readForm() {
  const data = Object.fromEntries(new FormData(form).entries());
  const numericFields = [
    "contractAmount",
    "duration",
    "advanceRatio",
    "progressRatio",
    "settlementRatio",
    "retentionRatio",
    "costRatio",
    "delayMonths",
    "ownerCredit",
    "receivableQuality",
  ];
  numericFields.forEach((field) => {
    data[field] = Number(data[field] || 0);
  });
  return data;
}

async function api(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, options);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `HTTP ${response.status}`);
  }
  return response.json();
}

function buildCashflow(data) {
  const months = data.duration + data.delayMonths + 4;
  const contract = data.contractAmount;
  const totalCost = contract * (data.costRatio / 100);
  const advance = contract * (data.advanceRatio / 100);
  const progressTotal = contract * (data.progressRatio / 100);
  const settlement = contract * (data.settlementRatio / 100);
  const retention = contract * (data.retentionRatio / 100);
  const rows = [];

  for (let month = 1; month <= months; month += 1) {
    let income = 0;
    if (month === 1) income += advance;
    const progressMonth = month - data.delayMonths;
    if (progressMonth >= 2 && progressMonth <= data.duration) {
      income += progressTotal / Math.max(1, data.duration - 1);
    }
    if (month === data.duration + data.delayMonths + 1) income += settlement;
    if (month === data.duration + data.delayMonths + 4) income += retention;

    let cost = 0;
    if (month <= data.duration) {
      const earlyPressure = month <= Math.ceil(data.duration * 0.35) ? 1.18 : 0.92;
      cost = (totalCost / data.duration) * earlyPressure;
    }
    rows.push({ month, income, cost, net: income - cost, gap: 0 });
  }

  let cumulative = 0;
  rows.forEach((row) => {
    cumulative += row.net;
    row.gap = cumulative;
  });
  return rows;
}

function scoreProject(data, rows) {
  const minGap = Math.min(...rows.map((row) => row.gap));
  const peakGapRatio = Math.abs(Math.min(0, minGap)) / Math.max(1, data.contractAmount);
  const paymentTotal = data.advanceRatio + data.progressRatio + data.settlementRatio + data.retentionRatio;
  const grossMargin = 100 - data.costRatio;

  const authenticity = clamp(82 + (paymentTotal === 100 ? 8 : -8), 0, 100);
  const repayment = clamp(data.ownerCredit - data.delayMonths * 4 + data.advanceRatio * 0.25, 0, 100);
  const costControl = clamp(55 + grossMargin * 2.1 - data.duration * 0.8, 0, 100);
  const financing = clamp(data.receivableQuality * 0.7 + data.ownerCredit * 0.25 - data.retentionRatio * 0.5, 0, 100);
  const cashSafety = clamp(92 - peakGapRatio * 140 - data.delayMonths * 2.5, 0, 100);

  const weighted =
    authenticity * 0.2 +
    repayment * 0.25 +
    costControl * 0.2 +
    financing * 0.2 +
    cashSafety * 0.15;

  let level = "低风险";
  let tone = "good";
  let summary = "项目具备较好融资和承接条件";
  if (weighted < 55) {
    level = "高风险";
    tone = "bad";
    summary = "不建议大额垫资或无增信授信";
  } else if (weighted < 70) {
    level = "谨慎";
    tone = "warn";
    summary = "可操作，但需补充确权和回款风控措施";
  } else if (weighted < 85) {
    level = "中低风险";
    tone = "good";
    summary = "适合在授信额度和回款监控下推进";
  }

  return {
    total: Math.round(weighted),
    level,
    tone,
    summary,
    peakGap: Math.abs(Math.min(0, minGap)),
    dimensions: [
      ["项目真实性", Math.round(authenticity), "合同付款结构与基础资料完整度"],
      ["回款确定性", Math.round(repayment), "业主信用、付款延迟与预付款覆盖"],
      ["成本可控性", Math.round(costControl), "毛利空间、工期和成本压力"],
      ["融资可获得性", Math.round(financing), "应收确权质量、业主资信和质保金影响"],
      ["现金流安全性", Math.round(cashSafety), "垫资峰值与延迟回款压力"],
    ],
  };
}

function buildRecommendations(data, score) {
  const financeAmount = Math.ceil(score.peakGap * 1.12);
  const recs = [];

  if (score.total >= 70 && data.receivableQuality >= 70) {
    recs.push([
      "应收账款保理 / 供应链金融",
      `建议以已完工进度款和确权应收为基础申请融资，初步建议额度 ${formatMoney(financeAmount)}，重点补齐验收单、进度确认单和付款承诺文件。`,
    ]);
  }

  if (data.advanceRatio < 10 || data.delayMonths >= 2) {
    recs.push([
      "施工周转授信",
      "项目存在前期垫资压力，建议配置流动资金贷款或循环授信，并按月监控累计资金缺口。授信放款条件应绑定工程进度与回款节点。",
    ]);
  }

  if (score.total < 70) {
    recs.push([
      "增信与承接控制",
      "建议要求业主补充付款来源证明、第三方担保或分阶段结算安排。未完成增信前，不建议扩大材料赊销或承担额外垫资。",
    ]);
  } else {
    recs.push([
      "项目经营管理",
      "建议建立月度经营看板，持续跟踪成本偏差、工程签证、应收账龄和授信使用率，避免利润被融资成本和延期回款侵蚀。",
    ]);
  }

  return recs;
}

function applyCalculation(data, calculation) {
  const rows = calculation.cashflow;
  const score = calculation.score;
  const recommendations = calculation.recommendations;
  const financeAmount = calculation.financeAmount;

  document.querySelector("#riskLevel").innerHTML = `<span class="tag ${score.tone}">${score.level}</span>`;
  document.querySelector("#riskSummary").textContent = score.summary;
  document.querySelector("#totalScore").textContent = `${score.total} 分`;
  document.querySelector("#peakGap").textContent = formatMoney(score.peakGap);
  document.querySelector("#financeNeed").textContent = formatMoney(financeAmount);
  document.querySelector("#financeType").textContent = score.total >= 70 ? "建议保理 + 周转授信组合" : "需增信后谨慎融资";

  document.querySelector("#cashflowRows").innerHTML = rows
    .map(
      (row) => `
        <tr>
          <td>第 ${row.month} 月</td>
          <td>${formatMoney(row.income)}</td>
          <td>${formatMoney(row.cost)}</td>
          <td>${formatMoney(row.net)}</td>
          <td>${formatMoney(row.gap)}</td>
        </tr>
      `
    )
    .join("");

  document.querySelector("#riskBars").innerHTML = score.dimensions
    .map(
      ([name, value, desc]) => `
        <div class="risk-item">
          <div class="risk-title">
            <strong>${name}</strong>
            <span>${value} 分 · ${desc}</span>
          </div>
          <div class="bar"><span style="width: ${value}%"></span></div>
        </div>
      `
    )
    .join("");

  document.querySelector("#recommendations").innerHTML = recommendations
    .map(
      ([title, body]) => `
        <div class="rec">
          <strong>${title}</strong>
          <p>${body}</p>
        </div>
      `
    )
    .join("");

  document.querySelector("#reportContent").innerHTML = `
    <h4>一、项目概况</h4>
    <p>${data.projectName}，业主单位为 ${data.owner}，施工企业为 ${data.contractor}，工程类型为 ${data.projectType}。合同金额 ${formatMoney(data.contractAmount)}，计划施工周期 ${data.duration} 个月。</p>
    <h4>二、现金流测算结论</h4>
    <p>按照当前付款节点、成本率和回款延迟假设，项目测算垫资峰值为 ${formatMoney(score.peakGap)}，建议融资准备额度为 ${formatMoney(financeAmount)}。项目现金流压力主要来自前期成本投入、进度款延迟和结算款后置。</p>
    <h4>三、风险评分结论</h4>
    <p>综合评分为 ${score.total} 分，风险等级为 ${score.level}。${score.summary}。</p>
    <ul>
      ${score.dimensions.map(([name, value, desc]) => `<li>${name}：${value} 分，${desc}。</li>`).join("")}
    </ul>
    <h4>四、融资与风控建议</h4>
    <ul>
      ${recommendations.map(([title, body]) => `<li><strong>${title}：</strong>${body}</li>`).join("")}
    </ul>
    <h4>五、下一步资料清单</h4>
    <ul>
      <li>工程合同、补充协议、付款节点说明。</li>
      <li>施工进度计划、已完工确认、验收资料。</li>
      <li>预算清单、成本计划、分包与材料采购合同。</li>
      <li>应收账款明细、确权文件、历史回款凭证。</li>
      <li>业主主体信用、财政或经营性付款来源证明。</li>
    </ul>
  `;

  drawChart(rows);
}

function drawChart(rows) {
  const canvas = document.querySelector("#cashflowChart");
  const context = canvas.getContext("2d");
  const width = canvas.width;
  const height = canvas.height;
  context.clearRect(0, 0, width, height);
  context.fillStyle = "#fbfcfd";
  context.fillRect(0, 0, width, height);

  const padding = 44;
  const values = rows.flatMap((row) => [row.income, row.cost, row.gap]);
  const max = Math.max(...values, 1);
  const min = Math.min(...values, 0);
  const scaleY = (value) => height - padding - ((value - min) / (max - min || 1)) * (height - padding * 2);
  const stepX = (width - padding * 2) / Math.max(1, rows.length - 1);

  context.strokeStyle = "#d9e0e8";
  context.lineWidth = 1;
  context.beginPath();
  context.moveTo(padding, scaleY(0));
  context.lineTo(width - padding, scaleY(0));
  context.stroke();

  function line(key, color) {
    context.strokeStyle = color;
    context.lineWidth = 3;
    context.beginPath();
    rows.forEach((row, index) => {
      const x = padding + index * stepX;
      const y = scaleY(row[key]);
      if (index === 0) context.moveTo(x, y);
      else context.lineTo(x, y);
    });
    context.stroke();
  }

  line("income", "#16834a");
  line("cost", "#b75d2a");
  line("gap", "#146c63");

  context.fillStyle = "#647084";
  context.font = "14px Microsoft YaHei, Arial";
  context.fillText("收入", width - 148, 26);
  context.fillStyle = "#16834a";
  context.fillRect(width - 176, 16, 20, 5);
  context.fillStyle = "#647084";
  context.fillText("成本", width - 94, 26);
  context.fillStyle = "#b75d2a";
  context.fillRect(width - 122, 16, 20, 5);
  context.fillStyle = "#647084";
  context.fillText("累计缺口", width - 42, 26);
  context.fillStyle = "#146c63";
  context.fillRect(width - 76, 16, 20, 5);
}

function render() {
  const data = readForm();
  const rows = buildCashflow(data);
  const score = scoreProject(data, rows);
  const recommendations = buildRecommendations(data, score);
  const financeAmount = Math.ceil(score.peakGap * 1.12);
  applyCalculation(data, { cashflow: rows, score, financeAmount, recommendations });
}

function loadSample() {
  form.projectName.value = "华东产业园二期厂房施工项目";
  form.owner.value = "华东智造产业园发展有限公司";
  form.contractor.value = "某建筑工程有限公司";
  form.projectType.value = "房建工程";
  form.contractAmount.value = 8200;
  form.duration.value = 12;
  form.advanceRatio.value = 10;
  form.progressRatio.value = 70;
  form.settlementRatio.value = 15;
  form.retentionRatio.value = 5;
  form.costRatio.value = 84;
  form.delayMonths.value = 2;
  form.ownerCredit.value = 78;
  form.receivableQuality.value = 76;
  render();
}

function fillForm(payload) {
  Object.entries(payload).forEach(([key, value]) => {
    if (form.elements[key]) form.elements[key].value = value;
  });
  render();
}

async function refreshBackendStatus() {
  try {
    const health = await api("/api/health");
    backendOnline = true;
    backendStatus.textContent = "已连接";
    backendNote.textContent = `数据将保存到 ${health.database}，附件和报告保存在本产品目录内。`;
    await loadProjects();
  } catch (error) {
    backendOnline = false;
    backendStatus.textContent = "未连接";
    backendNote.textContent = "当前仍可离线测算。需要保存、上传和报告文件时，请启动 server.py。";
  }
}

async function loadProjects() {
  if (!backendOnline) return;
  const projects = await api("/api/projects");
  const current = projectPicker.value;
  projectPicker.innerHTML = `<option value="">当前草稿</option>${projects
    .map((project) => `<option value="${project.id}">${project.name} · ${project.updatedAt}</option>`)
    .join("")}`;
  projectPicker.value = current;
}

async function saveProject() {
  if (!backendOnline) {
    backendNote.textContent = "后端未连接，暂不能保存。";
    return;
  }
  const payload = readForm();
  const result = await api("/api/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  form.id.value = result.project.id;
  applyCalculation(result.project.payload, result.project.calculation);
  backendNote.textContent = `项目已保存，编号 ${result.project.id}。`;
  await loadProjects();
}

async function loadSelectedProject() {
  const id = projectPicker.value;
  if (!id) {
    form.id.value = "";
    return;
  }
  const project = await api(`/api/projects/${id}`);
  fillForm(project.payload);
  form.id.value = project.id;
  applyCalculation(project.payload, project.calculation);
  backendNote.textContent = `已载入：${project.name}`;
}

async function uploadFile() {
  if (!backendOnline) {
    backendNote.textContent = "后端未连接，暂不能上传附件。";
    return;
  }
  if (!fileUpload.files.length) return;
  const fd = new FormData();
  fd.append("file", fileUpload.files[0]);
  const projectId = form.id.value;
  const result = await api(`/api/uploads${projectId ? `?project_id=${projectId}` : ""}`, {
    method: "POST",
    body: fd,
  });
  backendNote.textContent = `附件已上传：${result.name}，${Math.round(result.size / 1024)} KB。`;
  fileUpload.value = "";
}

async function generateServerReport() {
  if (!backendOnline) {
    backendNote.textContent = "后端未连接，暂不能生成报告文件。";
    return;
  }
  const result = await api("/api/reports", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(readForm()),
  });
  backendNote.innerHTML = `报告已生成：<a href="${API_BASE}${result.path}" target="_blank">${result.title}</a>`;
  window.open(`${API_BASE}${result.path}`, "_blank");
}

form.addEventListener("input", render);
form.addEventListener("change", render);
sampleButton.addEventListener("click", loadSample);
printButton.addEventListener("click", () => window.print());
saveButton.addEventListener("click", saveProject);
projectPicker.addEventListener("change", loadSelectedProject);
fileUpload.addEventListener("change", uploadFile);
serverReportButton.addEventListener("click", generateServerReport);
window.addEventListener("resize", render);

render();
refreshBackendStatus();
