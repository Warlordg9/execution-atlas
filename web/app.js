"use strict";
const $ = (id) => document.getElementById(id);
let data = initial,
  group = 0,
  index = 0,
  mode = "base",
  tab = "compare",
  rendered;
const current = () => data.groups[group].cases[index];
const fmt = (x, sign = true, digits = 2) =>
  (sign && x >= 0.005 ? "+" : "") +
  (Math.abs(x) < 0.005 ? 0 : x)
    .toLocaleString("ru-RU", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    })
    .replace("-", "−");
const amount = (n, sign = true) => fmt(n / 1e6, sign);
const impact = (v, isCost = true) =>
  '<b class="' +
  (v === 0 ? "" : (isCost ? v < 0 : v > 0) ? "pos" : "neg") +
  '">' +
  amount(v) +
  "</b>";
const fields = [
  ["timing", "Задержка"],
  ["spread", "Спред"],
  ["residual", "Отклонение цены"],
  ["fee", "Явные расходы"],
];
const kv = (name, value) =>
  '<div class="row"><span>' + name + "</span><b>" + value + "</b></div>";
const card = (title, value, sub) =>
  '<article><div class="gray">' +
  title +
  '</div><div class="value">' +
  value +
  '</div><p class="gray">' +
  sub +
  "</p></article>";
function results(r) {
  const x = { ...r, fee: r.fee * (mode === "base" ? 1 : 2) };
  x.cost = x.timing + x.spread + x.residual + x.fee;
  x.net = x.ideal - x.cost;
  return x;
}
function modal(title, content) {
  $("topic").textContent = title;
  $("content").innerHTML = content;
  if (!$("modal").open) $("modal").showModal();
  $("modal").scrollTop = 0;
}
function detail(i) {
  const c = current(),
    x = results(c.rows[i]),
    o = c.kind === "orders";
  let str = "<p>" + x.detail + "</p>";
  if (o)
    str +=
      kv("Решение", x.decision.replace("+00:00", "Z")) +
      kv("Поступление", x.arrival.replace("+00:00", "Z")) +
      kv(
        "Ориентир → mid → лучшая цена",
        x.reference + " → " + x.mid + " → " + x.touch,
      );
  else str += kv("Без издержек", amount(x.ideal));
  str +=
    fields.map(([k, name]) => kv(name, impact(x[k]))).join("") +
    kv("Всего затрат · " + c.ccy, impact(x.cost));
  if (!o) str += kv("После расходов · " + c.ccy, impact(x.net, false));
  if (o)
    str +=
      "<p><b>Исходные исполнения</b></p>" +
      x.fills
        .map(
          (f) =>
            "<p><b>" +
            f.id +
            "</b> · " +
            f.qty +
            " × " +
            f.price +
            " · сбор " +
            f.fee +
            "<br><small>" +
            f.utc +
            "</small></p>",
        )
        .join("");
  str +=
    '<p class="gray">' +
    (mode === "base" ? "Базовый расчёт" : "Удвоены только явные расходы") +
    " · " +
    c.ccy +
    " · До округления</p>";
  modal(x.label + " / " + x.id, str);
}
function acceptance() {
  const panel = $("audit"),
    gate = data.acceptance;
  panel.hidden = data.source !== "statement";
  if (panel.hidden) return;
  const stress = mode === "stress",
    review = gate?.verdict === "REVIEW";
  panel.className =
    "audit " + (!gate || stress ? "neutral" : review ? "review" : "passed");
  $("explain").hidden = !review;
  $("verdict").textContent = stress
    ? "Сценарий ×2 · вне контрольной сверки"
    : !gate
      ? "Без независимой контрольной таблицы"
      : review
        ? "Нужна проверка · расхождений " + gate.differences.length
        : "Проверка пройдена · все валюты";
  $("evidence").textContent = gate
    ? "База · " +
      gate.verdict +
      " · заявок " +
      gate.order_count +
      " · сделок " +
      gate.fill_count +
      " · допуск 0,01 · расчёт " +
      gate.run_id.slice(0, 12)
    : "Загрузите control.csv, чтобы сравнить каждую заявку и итоги по валютам.";
  $("explain").onclick = () => {
    modal(
      "Расхождения в базовом расчёте",
      '<p>Заявки и суммы по валютам проверяются отдельно. Полный список доступен в JSON.</p><div class="scroll"><table><thead><tr><th>Объект</th><th>Поле</th><th>Контроль</th><th>Расчёт</th></tr></thead><tbody id="diff"></tbody></table></div>',
    );
    const names = {
      fee: "Комиссия",
      cost: "Затраты",
      turnover: "Оборот",
      filled: "Объём",
      fill_count: "Сделок",
      orders: "Заявок",
      currency: "Валюта",
      status: "Статус",
      present: "Наличие (1 = да)",
    };
    for (const [scope, id, field, expected, actual] of gate.differences.slice(
      0,
      200,
    )) {
      const row = $("diff").insertRow();
      for (const value of [
        (scope === "order" ? "Заявка " : "Всего ") + id,
        names[field] || field,
        expected,
        actual,
      ])
        row.insertCell().textContent = value;
    }
    if (gate.differences.length > 200)
      $("content").querySelector("p").textContent += " Показаны первые 200.";
  };
}
function caseName(item) {
  if (item.kind !== "orders") return item.name;
  const n = item.counts.windows;
  const end = { one: "заявка", few: "заявки", many: "заявок", other: "заявок" }[
    new Intl.PluralRules("ru").select(n)
  ];
  return item.ccy + " · " + n + " " + end;
}
function show() {
  acceptance();
  const g = data.groups[group],
    c = current(),
    v = c[mode],
    k = c.counts,
    o = c.kind === "orders",
    n = c.rows.length;
  $("markets").innerHTML = data.groups
    .map(
      (g, i) =>
        '<button data-group="' +
        i +
        '" class="' +
        (group === i ? "on" : "") +
        '">' +
        g.name +
        "</button>",
    )
    .join("");
  $("variant").innerHTML = g.cases
    .map((s, i) => '<option value="' + i + '">' + caseName(s) + "</option>")
    .join("");
  $("variant").value = index;
  for (const [id, m] of [
    ["base", "base"],
    ["double", "stress"],
  ]) {
    $(id).classList.toggle("on", m === mode);
    $(id).setAttribute("aria-pressed", mode === m);
  }
  const sample =
    data.acceptance &&
    [
      "b9c06a82d9a608b40a26e1ab9aaa092c6614dbef1869575b9c0a02b73908f700",
      "45fe1bf6f10d1306023b27708513910889b911074e9efcf94ba4d39835bdc835",
      "f8373a52c249e82acd6cf1a2d18c6ffba6b350ddb8f8a62700c40f8a86f877fd",
    ].includes(data.input_hashes.orders);
  $("title").textContent = sample ? "Учебная сверка" : c.label;
  $("type").textContent = o
    ? data.source === "statement" && !sample
      ? "Локальная сверка"
      : "Синтетический журнал"
    : "Историческая симуляция";
  $("period").textContent =
    c.period +
    "   ·   " +
    caseName(c) +
    "   ·   " +
    (mode === "base" ? "Базовые расходы" : "Расходы ×2");
  $("reset").hidden = data === initial;
  const gaps = c.exceptions?.length || 0;
  $("note").classList.toggle("ok", gaps === 0);
  $("note").innerHTML = gaps
    ? "<span><b>Неполное исполнение.</b> " +
      (o
        ? "Без сделок — " +
          k.skipped +
          ", частично — " +
          k.open +
          ". Итог только по исполненным объёмам."
        : "Без входа — " +
          k.skipped +
          ", без подтверждённого выхода — " +
          k.open +
          ". Итог только по закрытым парам.") +
      '</span><button id="review">Проверить ↓</button>'
    : "<span>" +
      (o
        ? "Заявки и исполнения сопоставлены по идентификаторам."
        : "Закрыто " +
          n +
          " из " +
          k.signals +
          " сигналов. " +
          (g.name === "DeFi"
            ? "Проценты на резерв исключены."
            : "Объём проверен на лучшей цене.")) +
      "</span>";
  if (gaps)
    $("review").onclick = () => {
      tab = "gaps";
      table();
      $("caption").scrollIntoView({ block: "center" });
    };
  document
    .querySelectorAll(".currency")
    .forEach((e) => (e.textContent = c.ccy));
  const bps = v.turnover ? fmt((v.cost / v.turnover) * 10000) : "—";
  $("metrics").innerHTML =
    (o
      ? card("Затраты · " + c.ccy, amount(v.cost), "По исполненной части")
      : card("Итог · " + c.ccy, amount(v.net), "После расходов")) +
    (o
      ? card("Оборот", amount(v.turnover, false), c.ccy)
      : card("Без издержек", amount(v.ideal), "По цене решения")) +
    card(
      o ? "Явные расходы" : "Стоимость исполнения",
      amount(o ? v.fee : v.cost),
      bps + " б.п. всех затрат к обороту",
    ) +
    card(
      o ? "Полностью исполнено" : "Закрытые пары",
      (o ? n - k.open : n) + " / " + k.signals,
      o ? "Заявок всего · " + k.windows : "Окон наблюдения · " + k.windows,
    );
  $("chartTitle").textContent = o
    ? "Накопленные затраты"
    : "Накопленный результат";
  $("legend").innerHTML = o
    ? "<span>Все издержки</span><span>Явные расходы</span>"
    : "<span>После расходов</span><span>По цене решения</span>";
  $("axislabel").textContent = o
    ? "По времени решения"
    : "Один шаг — одна закрытая пара";
  $("inspect").hidden = !n;
  $("inspect").onclick = () =>
    detail(
      c.rows.reduce(
        (best, row, j) =>
          results(row).cost > results(c.rows[best]).cost ? j : best,
        0,
      ),
    );
  const max = Math.max(1, ...fields.map(([k]) => Math.abs(v[k])));
  $("items").innerHTML = fields
    .map(
      ([k, label]) =>
        '<div class="item"><div class="row"><span>' +
        label +
        "</span>" +
        impact(v[k]) +
        '</div><div class="bar"><div class="' +
        (v[k] < 0 ? "green" : "") +
        '" style="width:' +
        Math.abs((100 * v[k]) / max) +
        '%"></div></div></div>',
    )
    .join("");
  $("allcost").innerHTML = impact(v.cost);
  $("source").textContent =
    c.note +
    " " +
    (o
      ? "Числа из журнала не подтверждают достоверность исходных цен."
      : g.name === "MOEX"
        ? "Окна независимы. Остатки позиций в следующий эксперимент не переносятся."
        : "Всего 15 входов. 44 из 89 окон участвовали в выборе гипотезы.");
  $("agents").hidden = g.name !== "DeFi";
  $("gaps").hidden = g.name === "DeFi";
  $("gaps").textContent = "Исключения · " + gaps;
  table();
  draw();
}
const rules = {
  fixed: "Фиксированное правило",
  risk: "Контроль риска",
  ucb: "LinUCB",
  thompson: "Thompson Sampling",
};
const routes = {
  reserve: "Резерв",
  dynamic: "Ridge · размер",
  geometry: "Геометрия",
  trend: "Тренд",
  pair: "Пара",
  lp: "Uniswap LP",
  basis: "Базис",
  lending: "Кредитование",
};
function signal(x) {
  return x.ridge === null ? "Нет данных" : x.ridge > 0 ? "Вход" : "Резерв";
}
function agentDetail(i) {
  const d = data.defi.decisions[i];
  let html =
    "<p>Ridge · " +
    signal(d) +
    (d.ridge === null ? "" : " · оценка " + fmt(d.ridge)) +
    "</p>";
  html +=
    '<p class="gray">Фабрика v4 · базовая симуляция. Итог сверх ориентира DGS3MO в USDC. Оценки сопоставимы только внутри каждого алгоритма.</p>';
  for (const [k, name] of Object.entries(rules)) {
    const [route, score, excess] = d.actions[k];
    html +=
      kv(name, impact(excess, false)) +
      '<p class="gray">' +
      routes[route] +
      " · оценка " +
      fmt(score) +
      "</p>";
  }
  modal(d.day + " · 23:00 UTC", html);
}
function table() {
  const c = current(),
    o = c.kind === "orders",
    g = data.groups[group];
  document
    .querySelectorAll("[data-tab]")
    .forEach((x) => x.classList.toggle("on", x.dataset.tab === tab));
  let header, rows, caption;
  const tr = (cells, i) =>
    "<tr" +
    (i == null
      ? ""
      : ' data-id="' +
        i +
        '" class="' +
        (tab === "compare" && i === index ? "current" : "") +
        '"') +
    ">" +
    cells
      .map(
        (v, j) =>
          "<td>" +
          (j === 0 && i != null ? "<button>" + v + "</button>" : v) +
          "</td>",
      )
      .join("") +
    "</tr>";
  if (tab === "compare") {
    caption = o
      ? "Итоги по валютам считаются раздельно. Выберите строку для разбора."
      : g.name === "MOEX"
        ? "Последний столбец сравнивает только одинаковые окна для 10 акций. Для 1 000 акций состав выборки другой."
        : "Вход на 500 USDC. Количество ETH зависит от цены входа. Прокси Uniswap использует другой набор издержек.";
    header = o
      ? ["Журнал", "Заявок", "Без сделок", "Частично", "Оборот", "Затраты"]
      : [
          "Сценарий",
          "Пары",
          "Задержка",
          "Спред",
          "Отклонение",
          "Расходы",
          "Итог",
        ];
    if (!o && g.name === "MOEX") header.push("Общие " + g.cases[0].matched.n);
    rows = g.cases.map((s, i) => {
      const v = s[mode],
        q = s.counts;
      let cells = o
        ? [
            caseName(s),
            q.windows,
            q.skipped,
            q.open,
            amount(v.turnover, false),
            impact(v.cost),
          ]
        : [
            s.name,
            s.rows.length,
            amount(v.timing),
            amount(v.spread),
            amount(v.residual),
            amount(v.fee),
            impact(v.net, false),
          ];
      if (!o && g.name === "MOEX")
        cells.push(s.matched ? impact(s.matched[mode].net, false) : "—");
      return tr(cells, i);
    });
  } else if (tab === "agents") {
    caption =
      "Исходная фабрика · 89 решений, базовый сценарий, независимо от настроек выше. Нажмите на дату для разбора вкладов.";
    header = ["Дата UTC", "Ridge", ...Object.values(rules)];
    rows = data.defi.decisions.map((x, i) =>
      tr(
        [
          x.day,
          signal(x),
          ...Object.keys(rules).map((k) => routes[x.actions[k][0]]),
        ],
        i,
      ),
    );
  } else if (tab === "events") {
    caption =
      "Нажмите на строку для расчёта · " +
      c.ccy +
      " · " +
      (o ? "стоимость исполнения" : "результат по закрытым парам");
    header = [
      o ? "Заявка" : "Сигнал",
      o ? "Инструмент" : "Без затрат",
      ...fields.map((f) => f[1]),
      o ? "Затраты" : "Итог",
    ];
    rows = c.rows.map((r, i) => {
      const x = results(r);
      return tr(
        [
          x.id,
          o ? x.label : amount(x.ideal),
          ...fields.map(([k]) => amount(x[k])),
          impact(o ? x.cost : x.net, o),
        ],
        i,
      );
    });
  } else {
    header = ["Наблюдение", "Статус", "Описание"];
    caption = "Неисполненные объёмы не получают вымышленную цену.";
    rows = (c.exceptions || []).map((x) => tr(x));
  }
  $("caption").textContent = caption;
  $("head").innerHTML =
    "<tr>" + header.map((x) => "<th>" + x + "</th>").join("") + "</tr>";
  $("body").innerHTML =
    rows.join("") ||
    '<tr><td colspan="' + header.length + '">Нет записей</td></tr>';
  document.querySelector(".scroll").scrollTop = 0;
}
function draw() {
  const svg = $("plot"),
    c = current(),
    o = c.kind === "orders",
    a = [0],
    b = [0];
  for (const row of c.rows) {
    const x = results(row);
    a.push(a.at(-1) + (o ? x.cost : x.net) / 1e6);
    b.push(b.at(-1) + (o ? x.fee : x.ideal) / 1e6);
  }
  const w = svg.clientWidth || 660,
    h = svg.clientHeight || 230,
    left = w < 430 ? 45 : 58,
    right = w - 12,
    bot = h - 26;
  svg.setAttribute("viewBox", "0 0 " + w + " " + h);
  svg.setAttribute("preserveAspectRatio", "none");
  const min = Math.min(...a, ...b),
    max = Math.max(...a, ...b),
    span = max - min || 1;
  const f = 10 ** Math.floor(Math.log10(span / 4)),
    step =
      [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10].find((x) => x * f >= span / 4) * f;
  const lo = Math.floor(min / step) * step,
    hi = max === min ? step * 4 : Math.ceil(max / step) * step;
  const count = a.length - 1,
    X = (i) => left + ((right - left) * i) / Math.max(1, count),
    Y = (y) => bot - ((y - lo) / (hi - lo)) * (bot - 10);
  let s = "";
  for (let i = 0; i < 10 && lo + i * step <= hi + step * 0.001; i++) {
    const v = lo + i * step,
      y = Y(v),
      val =
        Math.abs(v) > 9999
          ? Intl.NumberFormat("en", { notation: "compact" }).format(v)
          : String(+v.toPrecision(4)).replace(".", ",");
    s +=
      '<path d="M' +
      left +
      " " +
      y +
      "H" +
      right +
      '" stroke="' +
      (Math.abs(v) < 1e-8 ? "#afc1c8" : "#e2eaed") +
      '"/><text x="' +
      (left - 8) +
      '" y="' +
      (y + 4) +
      '" text-anchor="end">' +
      val +
      "</text>";
  }
  const ticks = Math.min(w < 470 ? 3 : 6, count);
  for (let j = 0; j <= ticks && ticks; j++) {
    const i = Math.round((j * count) / ticks),
      id = c.rows[i - 1]?.id;
    const val = !i
      ? "Старт"
      : o
        ? "№ " + i
        : id.length === 8
          ? id.slice(0, 5)
          : id.slice(5).split("-").reverse().join(".");
    s +=
      '<text x="' +
      X(i) +
      '" y="' +
      (bot + 21) +
      '" text-anchor="' +
      (j === 0 ? "start" : j === ticks ? "end" : "middle") +
      '">' +
      val +
      "</text>";
  }
  for (const [series, color, dash] of [
    [b, "#8195ae", "5 4"],
    [a, "#008779", "none"],
  ]) {
    const line = series.map((y, i) => X(i) + "," + Y(y)).join(" ");
    s +=
      '<polyline points="' +
      line +
      '" stroke="' +
      color +
      '" stroke-width="' +
      (series === a ? 2.5 : 1.9) +
      '" stroke-dasharray="' +
      dash +
      '" stroke-linejoin="round" fill="none"/>';
    if (count)
      s +=
        '<circle cx="' +
        right +
        '" cy="' +
        Y(series[count]) +
        '" r="4" fill="' +
        color +
        '" stroke="white"/>';
  }
  svg.innerHTML = s + '<g id="cursor"></g>';
  rendered = { a, b, X, Y, count, left, right, w, bot };
  $("tip").hidden = true;
}
function hover(e, open) {
  const { a, X, Y, count, left, right, w, bot } = rendered;
  if (!count) return;
  const x = e.clientX - $("plot").getBoundingClientRect().left;
  const i = Math.max(
    1,
    Math.min(count, Math.round(((x - left) / (right - left)) * count)),
  );
  if (open) {
    detail(i - 1);
    return;
  }
  $("cursor").innerHTML =
    '<path d="M' +
    X(i) +
    " 7V" +
    bot +
    '" stroke="#8eb8b6" stroke-dasharray="3 3"/><circle cx="' +
    X(i) +
    '" cy="' +
    Y(a[i]) +
    '" r="4" fill="#006b5a"/>';
  $("tip").textContent =
    current().rows[i - 1].id + " · " + fmt(a[i]) + " " + current().ccy;
  $("tip").hidden = false;
  $("tip").style.left = Math.max(0, Math.min(X(i) + 9, w - 215)) + "px";
}
function reset() {
  group = 0;
  index = 0;
  mode = "base";
  tab = "compare";
  show();
}
$("markets").onclick = (e) => {
  if (e.target.dataset.group != null) {
    group = +e.target.dataset.group;
    index = 0;
    mode = "base";
    tab = "compare";
    show();
  }
};
$("variant").onchange = (e) => {
  index = +e.target.value;
  show();
};
$("base").onclick = () => {
  mode = "base";
  show();
};
$("double").onclick = () => {
  mode = "stress";
  show();
};
$("plot").onpointermove = (e) => hover(e, false);
$("plot").onclick = (e) => hover(e, true);
$("plot").onpointerleave = () => {
  $("cursor").innerHTML = "";
  $("tip").hidden = true;
};
$("body").onclick = (e) => {
  const tr = e.target.closest("tr[data-id]");
  if (!tr) return;
  if (tab === "agents") agentDetail(+tr.dataset.id);
  else if (tab === "events") detail(+tr.dataset.id);
  else {
    index = +tr.dataset.id;
    show();
    window.scrollTo(0, 0);
  }
};
document.querySelectorAll("[data-tab]").forEach(
  (b) =>
    (b.onclick = () => {
      tab = b.dataset.tab;
      table();
    }),
);
$("close").onclick = () => $("modal").close();
$("info").onclick = () =>
  modal(
    "Как читать расчёт",
    "<p><b>Точка отсчёта.</b> Сравниваем исполнение с ценой в момент решения для того же количества инструмента. У продаж меняется знак.</p><p><b>Задержка</b> отражает изменение средней цены к моменту поступления заявки. <b>Спред</b> — расстояние от средней до лучшей встречной цены. <b>Отклонение</b> — остаток до цены сделки.</p><p>Положительные суммы увеличивают затраты. Отрицательные улучшают результат. В стрессе удваиваются явные расходы. Сигналы и цены сохраняются.</p><p>В режиме сверки нет расчёта доходности. В исторических опытах показываем торговый результат без дохода резерва. Итоги разных валют не суммируются.</p>",
  );
$("json").onclick = () => {
  const a = document.createElement("a");
  a.download = "atlas-report.json";
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
  );
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
$("print").onclick = () => {
  tab = "compare";
  table();
  window.print();
};
$("reset").onclick = () => {
  $("content").replaceChildren();
  data = initial;
  reset();
};
$("upload").onclick = () => {
  if (!local) {
    modal(
      "Локальная сверка",
      "<p>Распакуйте архив приложения. Из его папки запустите в терминале</p><code>python3 -m atlas serve</code><p>Откройте http://127.0.0.1:8091 и нажмите «Сверить CSV». Потребуется Python 3.9 или новее. Посторонних пакетов нет.</p><p>Два примера лежат в папке examples. Для проверки исходных сделок используйте обезличенные данные.</p>",
    );
    return;
  }
  modal(
    "Сверка заявок и исполнений",
    '<p>Файлы обрабатывает локальный процесс на вашем компьютере. До 1 МиБ и 5 000 строк на файл. Примеры находятся в папке examples.</p><label>Заявки · orders.csv<input id="orders" type="file" accept=".csv"></label><label>Сделки · fills.csv<input id="fills" type="file" accept=".csv"></label><label>Контроль · control.csv <small>по желанию</small><input id="control" type="file" accept=".csv"></label><label>Карта столбцов · mapping.json <small>для нестандартных выгрузок</small><input id="mapping" type="file" accept=".json"></label><button class="primary" id="run">Рассчитать</button><p id="error" class="neg" role="alert"></p>',
  );
  $("run").onclick = async (e) => {
    const target = e.target;
    target.disabled = true;
    try {
      const files = {};
      const selected = ["orders", "fills", "control", "mapping"].map((k) => [
        k,
        $(k).files[0],
      ]);
      for (const [k, f] of selected) {
        if (!f && ["mapping", "control"].includes(k)) continue;
        if (!f?.size) throw Error("Выберите непустые файлы");
        if (f.size > (k === "mapping" ? 16384 : 1048576))
          throw Error(
            "Превышен размер файла. Для карты допустимо 16 КиБ, для CSV 1 МиБ.",
          );
        files[k] = new TextDecoder("utf-8", {
          fatal: true,
          ignoreBOM: true,
        }).decode(await f.arrayBuffer());
      }
      const reply = await fetch(files.control ? "/v1/pilot" : "/v1/reconcile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(files),
      });
      const d = await reply.json();
      if (
        !reply.ok &&
        !(reply.status === 409 && d.acceptance?.verdict === "REVIEW")
      )
        throw Error(d.error);
      if (target !== $("run") || !$("modal").open) return;
      data = d;
      $("content").replaceChildren();
      $("modal").close();
      reset();
    } catch (err) {
      if (target === $("run") && $("error"))
        $("error").textContent = err.message;
    } finally {
      target.disabled = false;
    }
  };
};
addEventListener("resize", draw);
addEventListener("beforeprint", draw);
addEventListener("afterprint", draw);
show();
