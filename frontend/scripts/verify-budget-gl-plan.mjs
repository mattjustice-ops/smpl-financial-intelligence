/**
 * Budget Engine P&L and cash drivers come from the loaded GL and statements: department lines from GL expense
 * types, stock comp from the GL, pay counted once from Headcount, non-pay cost of revenue / D&A / interest / tax / capex / prepaids from the prior year,
 * and no typed dollar amounts or rates standing in for them.
 *
 * Usage: node scripts/verify-budget-gl-plan.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(__dirname, '..');
const repo = path.join(root, '..');

let failed = 0;
function check(name, ok, detail = '') {
  if (ok) console.log(`  ok  ${name}`);
  else {
    failed += 1;
    console.error(`  FAIL ${name}${detail ? ` — ${detail}` : ''}`);
  }
}

const be = fs.readFileSync(path.join(root, 'public/budget-engine/index.html'), 'utf8');

console.log('budget engine has no typed spend or rates');
check('no typed flatMonthly amounts', !/flatMonthly:\s*[\d.]/.test(be));
check('pay is not split by a department share of G&A', !/\bpayShare\b/.test(be));
check('no percent-of-pay lines', !/\bpctPay\b/.test(be) && !/\bplRates\b/.test(be));
for (const k of ['cogsOtherPctRev', 'capexPctRev', 'prepaidMonthlyDelta', 'taxRatePct']) {
  check(`STATE.${k} defaults to data (null)`, new RegExp(`\\n  ${k}: null,`).test(be));
}
for (const k of ['sbcPctRev', 'arPctRev', 'apPctOpex', 'planArPct', 'planApPct']) {
  check(`no ${k}`, !new RegExp(`\\b${k}\\b`).test(be));
}
check('no typed D&A or interest', !/const da = \d/.test(be) && !/const interest = \d/.test(be));
check('no typed tax rate', !/pretax \* 0\.\d/.test(be));
check('no cash target text', !/\$30M Dec cash/.test(be));

console.log('quarter cash columns roll forward');
{
  const start = be.indexOf('function quarterCfCtxCell(');
  let depth = 0, end = -1;
  for (let i = be.indexOf('{', start); i < be.length; i++) {
    if (be[i] === '{') depth += 1;
    else if (be[i] === '}' && --depth === 0) { end = i + 1; break; }
  }
  const ctx = {
    fmtM: v => (v / 1e6).toFixed(2),
    rows: {
      '2026-01': { beginning_cash: 29.47e6, ending_cash: 28.79e6, net_change: -0.68e6 },
      '2026-02': { beginning_cash: 28.79e6, ending_cash: 27.87e6, net_change: -0.92e6 },
      '2026-03': { beginning_cash: 27.87e6, ending_cash: 29.08e6, net_change: 1.21e6 },
    },
  };
  ctx.tsStmtRow = p => ctx.rows[p] || null;
  vm.runInNewContext(`${be.slice(start, end)}; this.f = quarterCfCtxCell;`, ctx);
  const q = { months: ['2026-01', '2026-02', '2026-03'] };
  const beg = Number(ctx.f(q, { k: 'beginning_cash' })), net = Number(ctx.f(q, { k: 'net_change' })), endC = Number(ctx.f(q, { k: 'ending_cash' }));
  check('quarter opens at its first month and closes at its last', beg === 29.47 && endC === 29.08, `${beg} / ${endC}`);
  check('quarter beginning + net change = ending', Math.abs(beg + net - endC) < 0.011, `${beg} + ${net} vs ${endC}`);
}

console.log('deferred commissions tie within a cent');
{
  const start = be.indexOf('function tiesWithinACent(');
  const end = be.indexOf('\n}', start) + 2;
  const ctx = {};
  vm.runInNewContext(`${be.slice(start, end)}; this.f = tiesWithinACent;`, ctx);
  check('a one-cent rounding difference ties', ctx.f(5182850.21 - 5182850.22) && ctx.f(0.01) && ctx.f(0));
  check('two cents or more do not tie', !ctx.f(0.02) && !ctx.f(-21007.85));
  check('every commission tie check uses it', (be.match(/tiesWithinACent\(/g) || []).length === 4
    && !/Math\.abs\((tie\.diff|curTie)\) [<>]=? 0\.01/.test(be));
}

console.log('pay is counted once');
{
  const fn = name => {
    const start = be.indexOf(`function ${name}(`);
    let depth = 0;
    for (let i = be.indexOf('{', be.indexOf(')', start)); i < be.length; i++) {
      if (be[i] === '{') depth += 1;
      else if (be[i] === '}' && --depth === 0) return be.slice(start, i + 1);
    }
    throw new Error(`${name} not found`);
  };
  const rows = {
    'cogs|Support|Labor': 60, 'cogs|Support|Stock-Based Compensation': 5, 'cogs|Engineering|Cloud Hosting': 200,
    'cogs|Cloud Ops|Labor': 10, 'ga|Support|Salaries and Wages': 30, 'ga|Support|Payroll Taxes': 10,
  };
  const ctx = {
    WF_GROUPS: { GROUPS: [{ key: 'ga', depts: ['Finance', 'Support'] }], groupOf: x => (x === 'Finance' || x === 'Support' ? 'ga' : null) },
    PL_GL_SBC_TYPE: 'Stock-Based Compensation', HC_BOP_LOCK: { ga: 10 }, BUDGET_YEAR: 2027, CLOSE_MONTH: '2026-09',
    plGlRunRate: () => ({ byDept: { Support: { 'Salaries and Wages': 30, 'Payroll Taxes': 10, Software: 99 } },
      cogsByDept: { Support: { Labor: 60, 'Stock-Based Compensation': 5 }, Engineering: { 'Cloud Hosting': 200 } } }),
    yearPeriods: () => ['2026-01', '2026-02'],
    loadedStmtSum: (m, s, field) => ({ cogs: 550, revenue: 1000 }[field]),
    window: { SMPLOutlook: { getWarehouseGlExpenseTypes: () => rows } },
  };
  const types = /const PL_GL_PAY_TYPES = .*?;/.exec(be)[0];
  const names = ['plCogsIsPeople', 'plCogsPayShare', 'plDeptPay', 'plSbcForHeads', 'plCogsPeople', 'priorYearCogsOtherPct'];
  vm.runInNewContext(`${types}\n${names.map(fn).join('\n')}\nObject.assign(this, { ${names.join(', ')} });`, ctx);
  const hcRow = { ending: { ga: 12 }, deptPay: {
    Support: { wages: 80, bonus: 5, payrollTax: 6, benefits: 7, k401: 2, severance: 9 },
    Finance: { wages: 50, bonus: 0, payrollTax: 0, benefits: 0, k401: 0, severance: 0 },
  } };
  const s = ctx.plDeptPay(hcRow, 'Support');
  const near = (a, b) => Math.abs(a - b) < 1e-9;
  check('the cost of revenue share is the GL split', near(ctx.plCogsPayShare('Support'), 0.6) && ctx.plCogsPayShare('Finance') === 0);
  check('both sides add up to Headcount pay', near(s.cogs, 60) && near(s.wages, 32)
    && near(s.cogs + s.wages + s.bonus + s.payrollTax + s.benefits + s.k401 + s.severance, 109));
  check('a department with no cost of revenue pay stays in operating expense', near(ctx.plDeptPay(hcRow, 'Finance').wages, 50));
  const people = ctx.plCogsPeople(hcRow);
  check('cost of revenue stock comp moves with heads', near(people.laborTotal, 60) && near(people.sbcTotal, 6));
  check('the rate on revenue leaves out planned people and keeps labor no plan group covers', near(ctx.priorYearCogsOtherPct(), 42));
}

console.log('budget engine reads the GL and statements');
check('department lines come from GL expense types', /function plGlSectionLines\(/.test(be) && /getWarehouseGlExpenseTypes/.test(be));
check('each G&A department carries its own pay', /function plGaSections\(/.test(be) && /plDeptPay\(hcRow, dept\)/.test(be));
check('stock comp scales with planned heads', /from === 'gl_sbc'/.test(be) && /plSbcForHeads\(line\.runRate, hcRow, sec\.hcKey\)/.test(be));
check('no rate on revenue plans cost of revenue pay', !/priorYearPctRev\('is', 'cogs'\)/.test(be) && /function priorYearCogsOtherPct\(/.test(be));
check('capex rate from the last 12 closed months of GL', /: trailingCapex\(\)\.pct,/.test(be) && /api\.trailingCapex\(CLOSE_MONTH\)/.test(be) && !/priorYearPctRev\('cfs'/.test(be));
check('D&A and interest at the prior-year run-rate', /priorYearIsRunRate\('da'\)/.test(be) && /priorYearIsRunRate\('interest'\)/.test(be));
check('prepaids from loaded balance sheets', /getLoadedStatementRow\(p, 'bs'/.test(be));
check('cash add-back uses planned stock comp', /const sbc = r\.sbc \|\| 0;/.test(be));
check('missing drivers are flagged', /statement drivers not loaded/.test(be) && /Cash-flow drivers not loaded/.test(be)
  && /expense type for \$\{plRunRateLabel\(\)\} is not loaded/.test(be));

console.log('payroll types match the backend GL payroll mapping');
const py = fs.readFileSync(path.join(repo, 'backend/app/services/workforce/gl_payroll.py'), 'utf8');
const pySet = name => {
  const m = new RegExp(`${name} = frozenset\\(\\{([^}]*)\\}\\)`).exec(py);
  return m ? [...m[1].matchAll(/"([^"]+)"/g)].map(x => x[1]) : null;
};
const backendPay = ['WAGES_TYPES', 'BONUS_TYPES', 'BENEFITS_TYPES', 'COMMISSION_TYPES'].map(pySet);
check('backend payroll type sets found', backendPay.every(Boolean));
const elsewhere = /const PL_GL_PLANNED_ELSEWHERE = new Set\(\[([\s\S]*?)\]\);/.exec(be);
check('PL_GL_PLANNED_ELSEWHERE defined', !!elsewhere);
if (elsewhere && backendPay.every(Boolean)) {
  const fe = new Set([...elsewhere[1].matchAll(/'([^']+)'/g)].map(x => x[1].toLowerCase()));
  const missing = backendPay.flat().filter(t => !fe.has(t));
  check('every backend payroll type is planned on Headcount or commissions', missing.length === 0, missing.join(', '));
  check('marketing programs are planned on GTM', fe.has('marketing programs'));
}

console.log('outlook exposes GL expense types');
for (const rel of ['public/shared/smpl-outlook.js', 'canonical/shared/smpl-outlook.js']) {
  const src = fs.readFileSync(path.join(root, rel), 'utf8');
  check(`${rel} hydrates gl_expense_types`, /TS_BLOCKS = \[[^\]]*"gl_expense_types"/.test(src));
}
check('canonical smpl-outlook.js matches public',
  fs.readFileSync(path.join(root, 'public/shared/smpl-outlook.js'), 'utf8')
  === fs.readFileSync(path.join(root, 'canonical/shared/smpl-outlook.js'), 'utf8'));

const win = { SMPL_CLOSE_MONTH: '2026-06', addEventListener() {}, removeEventListener() {} };
win.window = win;
vm.runInNewContext(fs.readFileSync(path.join(root, 'public/shared/smpl-outlook.js'), 'utf8'), { window: win, console });
const SO = win.SMPLOutlook;
check('getWarehouseGlExpenseTypes exported', typeof SO.getWarehouseGlExpenseTypes === 'function');
check('getLoadedStatementRow exported', typeof SO.getLoadedStatementRow === 'function');
win.SMPL_DEMO_TS_DATA = {
  Actual: { gl_expense_types: { '2026-05': { 'ga|Finance|Software': 99 } }, bs: { '2026-05': { prepaids: 99 } } },
  Forecast: { gl_expense_types: { '2026-11': { 'ga|Finance|Software': 99 } }, bs: { '2026-12': { prepaids: 99 } } },
};
check('embedded demo statement is not read', SO.getWarehouseGlExpenseTypes('2026-05', '2026-06') == null);
win.SMPL_LIVE_OUTLOOK = true;
win.SMPL_TS_DATA = {
  Actual: { gl_expense_types: { '2026-05': { 'ga|Finance|Software': 10 } }, bs: { '2026-05': { prepaids: 7 } } },
  Forecast: { gl_expense_types: { '2026-11': { 'ga|Finance|Software': 20 } }, bs: { '2026-12': { prepaids: 9 } } },
};
win.SMPL_HISTORY = { bs: { '2025-12': { prepaids: 5 } } };
check('closed month reads Actual', SO.getWarehouseGlExpenseTypes('2026-05', '2026-06')['ga|Finance|Software'] === 10);
check('open month reads Forecast', SO.getWarehouseGlExpenseTypes('2026-11', '2026-06')['ga|Finance|Software'] === 20);
check('month not loaded reads null', SO.getWarehouseGlExpenseTypes('2026-08', '2026-06') === null);
check('statement row reads HISTORY for prior years', SO.getLoadedStatementRow('2025-12', 'bs', '2026-06').prepaids === 5);
check('statement row reads Forecast after close', SO.getLoadedStatementRow('2026-12', 'bs', '2026-06').prepaids === 9);

console.log('backend sends GL expense types');
const payload = fs.readFileSync(path.join(repo, 'backend/app/services/reporting/three_statement_payload.py'), 'utf8');
check('scenario block includes gl_expense_types', /"gl_expense_types":/.test(payload) && /build_expense_type_rows\(/.test(payload));

if (failed) {
  console.error(`\n${failed} check(s) failed`);
  process.exit(1);
}
console.log('\nall budget GL plan checks passed');
