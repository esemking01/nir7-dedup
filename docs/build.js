// Сборка отчета НИР в .docx по требованиям кафедры (ГОСТ 7.32, руководство по нормоконтролю)
const fs = require("fs");
const path = require("path");
const {
  Document, Packer, Paragraph, TextRun, ImageRun, Table, TableRow, TableCell, AlignmentType,
  WidthType, BorderStyle, Footer, PageNumber, TabStopType, HeadingLevel, PageBreak,
  LineRuleType, VerticalAlign, LeaderType,
} = require("docx");

const data = JSON.parse(fs.readFileSync("report.json", "utf8"));
const pages = fs.existsSync("pages.json") ? JSON.parse(fs.readFileSync("pages.json", "utf8")) : {};
const FONT = "Times New Roman";
const SZ = 24;                // 12 пт (как в шаблоне кафедры)
const TEXT_W = 9354;          // 210 − 30 − 15 мм в twips
const LINE15 = { line: 360, lineRule: LineRuleType.AUTO };
const LINE1 = { line: 240, lineRule: LineRuleType.AUTO };
const IND = 709;              // 1,25 см

const run = (text, o = {}) => new TextRun({ text, font: FONT, size: o.size || SZ, bold: o.bold, italics: o.italics });

// разбор нижних индексов вида x_в, x_{...}, x_K  -> TextRun с subScript
function richRuns(text, o = {}) {
  const parts = [];
  const re = /_\{([^}]*)\}|_([А-Яа-яЁё]+|[A-Z]{1,2})(?![A-Za-z])/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) parts.push(run(text.slice(last, m.index), o));
    parts.push(new TextRun({ text: m[1] || m[2], font: FONT, size: o.size || SZ, subScript: true, bold: o.bold }));
    last = re.lastIndex;
  }
  if (last < text.length) parts.push(run(text.slice(last), o));
  return parts;
}

const para = (text, o = {}) => new Paragraph({
  children: richRuns(text, o),
  alignment: o.align || AlignmentType.JUSTIFIED,
  indent: o.noIndent ? undefined : { firstLine: IND },
  spacing: { ...(o.single ? LINE1 : LINE15), before: o.before || 0, after: o.after || 0 },
  keepNext: o.keepNext,
  heading: o.heading,
  pageBreakBefore: o.pageBreakBefore,
});
const empty = (single = true) => new Paragraph({ children: [run("")], spacing: { ...(single ? LINE1 : LINE15) } });

let counts = { fig: 0, table: 0 };
const toc = [];
const body = [];

function heading(level, text) {
  toc.push({ level, text });
  if (level === 0) {
    return new Paragraph({
      children: [run(text, { bold: true })], alignment: AlignmentType.CENTER, heading: HeadingLevel.HEADING_1,
      pageBreakBefore: true, spacing: { ...LINE15, after: 240 }, keepNext: true,
    });
  }
  if (level === 1) {
    return new Paragraph({
      children: [run(text, { bold: true })], alignment: AlignmentType.LEFT, heading: HeadingLevel.HEADING_1,
      indent: { firstLine: IND }, pageBreakBefore: true, spacing: { ...LINE15, after: 240 }, keepNext: true,
    });
  }
  return new Paragraph({
    children: [run(text, { bold: true })], alignment: AlignmentType.LEFT, heading: HeadingLevel.HEADING_2,
    indent: { firstLine: IND }, spacing: { ...LINE15, before: 240, after: 120 }, keepNext: true, keepLines: true,
  });
}

const border = { style: BorderStyle.SINGLE, size: 4, color: "000000" };
const borders = { top: border, bottom: border, left: border, right: border };

function table(b) {
  counts.table++;
  const ncol = b.rows[0].length;
  const w = b.widths || Array(ncol).fill(Math.floor(100 / ncol));
  const sum = w.reduce((a, c) => a + c, 0);
  const cols = w.map((x) => Math.floor(TEXT_W * x / sum));
  cols[cols.length - 1] += TEXT_W - cols.reduce((a, c) => a + c, 0);
  const fsz = b.small ? 18 : 22;
  const rows = b.rows.map((r, ri) => {
    if (r.length !== ncol) throw new Error("Строка таблицы «" + b.cap + "»: " + r.join("|"));
    return new TableRow({
      tableHeader: ri === 0, cantSplit: true,
      children: r.map((c, ci) => new TableCell({
        borders, width: { size: cols[ci], type: WidthType.DXA }, verticalAlign: VerticalAlign.CENTER,
        margins: { top: 30, bottom: 30, left: 80, right: 80 },
        children: [new Paragraph({
          children: richRuns(c, { size: fsz, bold: ri === 0 }),
          alignment: ri === 0 ? AlignmentType.CENTER : (ci === 0 ? AlignmentType.LEFT : AlignmentType.CENTER),
          spacing: LINE1, keepNext: ri < b.rows.length - 1,
        })],
      })),
    });
  });
  return [
    empty(),
    new Paragraph({ children: richRuns(b.cap), alignment: AlignmentType.LEFT, spacing: LINE1, keepNext: true }),
    new Table({ width: { size: TEXT_W, type: WidthType.DXA }, columnWidths: cols, rows }),
    empty(),
  ];
}

function figure(b) {
  counts.fig++;
  const file = path.resolve(b.path);
  const buf = fs.readFileSync(file);
  // размеры PNG из заголовка
  const wpx = buf.readUInt32BE(16), hpx = buf.readUInt32BE(20);
  let wcm = b.w, hcm = b.w * hpx / wpx;
  if (hcm > 20) { hcm = 20; wcm = hcm * wpx / hpx; }
  const toPx = (cm) => Math.round(cm / 2.54 * 96);
  return [
    empty(),
    new Paragraph({
      children: [new ImageRun({ data: buf, type: "png", transformation: { width: toPx(wcm), height: toPx(hcm) } })],
      alignment: AlignmentType.CENTER, spacing: LINE1, keepNext: true,
    }),
    new Paragraph({ children: richRuns(b.cap), alignment: AlignmentType.CENTER, spacing: { ...LINE1, before: 120 } }),
    empty(),
  ];
}

function equation(b) {
  return new Paragraph({
    children: [new TextRun({ text: "\t", font: FONT, size: SZ }), ...richRuns(b.text),
      new TextRun({ text: "\t(" + b.n + ")", font: FONT, size: SZ })],
    tabStops: [{ type: TabStopType.CENTER, position: Math.round(TEXT_W / 2) },
      { type: TabStopType.RIGHT, position: TEXT_W }],
    spacing: { ...LINE15, before: 200, after: 200 },
  });
}

function code(text) {
  return text.split("\n").map((l) => new Paragraph({
    children: [new TextRun({ text: l.length ? l : " ", font: "Courier New", size: 17 })],
    spacing: { line: 220, lineRule: LineRuleType.AUTO }, keepLines: true,
  }));
}

function refstat() {
  const total = pages.__total || 0;
  const t = `Отчет ${total} с., ${pages.__figs || 0} рис., ${pages.__tables || 0} табл., ${data.bib.length} источн., 2 прил.`;
  return para(t, { after: 120 });
}

function tocBlock() {
  return toc.filter((e) => e.text !== "СОДЕРЖАНИЕ" && e.text !== "РЕФЕРАТ").map((e) => new Paragraph({
    children: [run(e.text), new TextRun({ text: "\t" + (pages[e.text] || "0"), font: FONT, size: SZ })],
    tabStops: [{ type: TabStopType.RIGHT, position: TEXT_W, leader: LeaderType.DOT }],
    indent: { left: e.level === 2 ? 280 : 0, hanging: 0 }, spacing: LINE15,
  }));
}

// ---------------- основная часть
let tocIndex = -1;
let firstApp = true;
for (const b of data.blocks) {
  switch (b.t) {
    case "H0": body.push(heading(0, b.text)); break;
    case "H1": body.push(heading(1, b.text)); break;
    case "H2": body.push(heading(2, b.text)); break;
    case "p": case "NOIND": body.push(para(b.text)); break;
    case "li": body.push(para("– " + b.text)); break;
    case "table": body.push(...table(b)); break;
    case "fig": body.push(...figure(b)); break;
    case "eq": body.push(equation(b)); break;
    case "abbr": body.push(new Paragraph({
      children: [run(b.a), run("\t– " + b.b)],
      tabStops: [{ type: TabStopType.LEFT, position: 1100 }], indent: { left: 1100, hanging: 1100 }, spacing: LINE15,
    })); break;
    case "REFSTAT": body.push(refstat()); break;
    case "TOC": tocIndex = body.length; break;
    case "BIB": data.bib.forEach((t, k) => body.push(para(`${k + 1}. ${t}`))); break;
    case "app": {
      toc.push({ level: 0, text: `${b.a}. ${b.b}` });
      body.push(new Paragraph({ children: [run(b.a, { bold: true })], alignment: AlignmentType.CENTER,
        heading: HeadingLevel.HEADING_1, pageBreakBefore: true, spacing: LINE15, keepNext: true }));
      body.push(new Paragraph({ children: [run(b.b, { bold: true })], alignment: AlignmentType.CENTER,
        spacing: { ...LINE15, after: 240 }, keepNext: true }));
      break;
    }
    case "CAPT": body.push(new Paragraph({ children: [run(b.text)], spacing: { ...LINE1, before: 200, after: 120 }, keepNext: true })); break;
    case "code": body.push(...code(b.text)); break;
    default: throw new Error("неизвестный блок " + b.t);
  }
}
body.splice(tocIndex, 0, ...tocBlock());

// ---------------- титульный лист
const T = (text, o = {}) => new Paragraph({
  children: [run(text, o)], alignment: o.align || AlignmentType.CENTER, spacing: { ...LINE1, after: o.after || 0, before: o.before || 0 },
  indent: o.left ? { left: o.left } : undefined, tabStops: o.tabs,
});
const sig = (label, who, sub, left) => [
  new Paragraph({ children: [run(label, { bold: true }), run("\t________/ " + who + " /", { bold: true })],
    indent: { left }, tabStops: [{ type: TabStopType.LEFT, position: left + 2300 }], spacing: { ...LINE1, before: 200 } }),
  new Paragraph({ children: [run(sub, { size: 16 })], indent: { left: left + 2400 }, spacing: LINE1 }),
];
const title = [
  T("МИНИСТЕРСТВО НАУКИ И ВЫСШЕГО ОБРАЗОВАНИЯ РОССИЙСКОЙ ФЕДЕРАЦИИ", { size: 18 }),
  T("", { size: 18 }),
  T("ФЕДЕРАЛЬНОЕ ГОСУДАРСТВЕННОЕ АВТОНОМНОЕ ОБРАЗОВАТЕЛЬНОЕ УЧРЕЖДЕНИЕ ВЫСШЕГО ОБРАЗОВАНИЯ", { size: 14, bold: true }),
  T("«НАЦИОНАЛЬНЫЙ ИССЛЕДОВАТЕЛЬСКИЙ ТЕХНОЛОГИЧЕСКИЙ УНИВЕРСИТЕТ «МИСИС»", { size: 18, bold: true, after: 600 }),
  T("Институт ИТКН", { align: AlignmentType.LEFT }),
  T("Кафедра инженерной кибернетики", { align: AlignmentType.LEFT }),
  T("Направление подготовки: 01.03.04 прикладная математика", { align: AlignmentType.LEFT }),
  T("Квалификация (степень): бакалавр", { align: AlignmentType.LEFT }),
  T("Группа: БПМ-23-ПО-3", { align: AlignmentType.LEFT, after: 1300 }),
  T("ОТЧЕТ", { size: 72, bold: true }),
  T("ПО НАУЧНО-ИССЛЕДОВАТЕЛЬСКОЙ РАБОТЕ", { size: 48, bold: true, after: 300 }),
  T("на тему: «Разработка гибридного алгоритма поиска нечетких дубликатов записей в клиентской базе данных»", { after: 200 }),
  T("7-й семестр", { size: 36, bold: true }),
  T("2026 ÷ 2027 уч. год.", { after: 500 }),
  ...sig("Студент", "Семенов Е.А.", "подпись                       Фамилия И.О.", 2600),
  ...sig("Руководитель НИР", "доцент, к.т.н. Широков А.И.", "подпись              должность, уч. степ. Фамилия И.О.", 2600),
  T("Оценка:          ___________________________", { bold: true, align: AlignmentType.LEFT, left: 2600, before: 300 }),
  T("Дата защиты:   ___________________________", { bold: true, align: AlignmentType.LEFT, left: 2600, before: 120 }),
  T("Утвердил:", { bold: true, size: 32, align: AlignmentType.LEFT, left: 2600, before: 400 }),
  new Paragraph({ children: [run("Председатель комиссии  _____________/_______________/", { bold: true })],
    indent: { left: 2600 }, spacing: LINE1 }),
  new Paragraph({ children: [run("подпись                          Фамилия И.О.", { size: 16 })], indent: { left: 5300 }, spacing: LINE1 }),
  T("Москва 2026", { bold: true, before: 2600 }),
];

const doc = new Document({
  styles: {
    default: { document: { run: { font: FONT, size: SZ } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: SZ, bold: true, color: "000000" }, paragraph: { spacing: { before: 0, after: 240 }, outlineLevel: 0, keepNext: true } },
      { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { font: FONT, size: SZ, bold: true, color: "000000" }, paragraph: { spacing: { before: 240, after: 120 }, outlineLevel: 1, keepNext: true } },
    ],
  },
  sections: [
    { properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 794, bottom: 794, left: 1134, right: 567 } } },
      children: title },
    { properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1134, bottom: 1134, left: 1701, right: 850, footer: 567 } } },
      footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER,
        children: [new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 24 })] })] }) },
      children: body },
  ],
});
Packer.toBuffer(doc).then((buf) => {
  fs.writeFileSync("НИР7_Семенов.docx", buf);
  fs.writeFileSync("toc.json", JSON.stringify(toc));
  console.log("ok", counts);
});
