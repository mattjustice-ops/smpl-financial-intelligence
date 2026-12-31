/**
 * A saved budget carries what the Budget Engine planned: accounts by department, cost of revenue by vendor,
 * the revenue split, income tax, headcount, its people, requisitions and quotas. The rows add up to the statements or nothing is saved.
 *
 * Usage: node scripts/verify-budget-version-export.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const be = fs.readFileSync(path.join(root, 'public/budget-engine/index.html'), 'utf8').replace(/\r\n/g, '\n');

let failed = 0;
function check(name, ok, detail = '') {
  if (ok) console.log(`  ok  ${name}`);
  else {
    failed += 1;
    console.error(`  FAIL ${name}${detail ? ` - ${detail}` : ''}`);
  }
}

/** Source of `function name(...) { ... }` from the Budget Engine, braces balanced. */
function fnSource(name) {
  const start = be.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`${name} not found`);
  let depth = 0;
  for (let i = be.indexOf('{', be.indexOf(')', start)); i < be.length; i++) {
    if (be[i] === '{') depth += 1;
    else if (be[i] === '}' && --depth === 0) return be.slice(start, i + 1);
  }
  throw new Error(`${name} not closed`);
}

const P = '2027-01';
const acct = (line, department, expense_type, account_number, account_name, amount) =>
  ({ line, department, expense_type, account_number, account_name, account_group: 'g', amount });
const WF_GROUPS = createRequire(import.meta.url)('../public/shared/smpl-workforce-groups.js');
const pay = x => ({ wages: 0, bonus: 0, payrollTax: 0, benefits: 0, k401: 0, severance: 0, ...x });
const ctx = {
  plCogsPayShare: dept => (dept === 'Support' ? 0.625 : 0),
  console, WF_GROUPS, STATE: { hcReqs: [] },
  plGroupDepts: key => ({ sales: ['Sales'], rd: ['Engineering', 'Product'] }[key]),
  computeSalesPlan: () => ({ byPeriod: { [P]: { totalMonthQuota: 125000, reps: [
    { id: 'E1', group: 'nb', annual: 1200000, ramp: 1 }, { seat: 'sales:Sales:0', group: 'nb', annual: 600000, ramp: 0.5 },
  ] } } }),
  salesTeamInputs: () => ({ quota_types: {}, employees: [] }),
  activeHcCfg: () => ({ freeze: { rd: true } }), hcReqShown: r => r.id, hcDeptLabel: key => key,
  BUD_P: [P], BUDGET_YEAR: 2027, MO: ['Jan'], BUDGET_ACCOUNTS_STATE: 'ok',
  PL_GL_WAGES_TYPE: 'Salaries and Wages', PL_GL_SBC_TYPE: 'Stock-Based Compensation',
  BUDGET_ACCOUNTS: {
    accounts: [
      acct('cogs', 'Engineering', 'Cloud Hosting', '5000', 'Cloud Hosting COGS', 300),
      acct('cogs', 'Support', 'Labor', '5010', 'Customer Support Labor COGS', 100),
      acct('ga', 'Support', 'Salaries and Wages', '6100', 'Base Salaries', 40),
      acct('sm', 'Sales', 'Salaries and Wages', '6100', 'Base Salaries', 50),
      acct('sm', 'Sales', 'Payroll Taxes', '6110', 'Payroll Taxes', 5),
      acct('sm', 'Sales', 'Benefits', '6120', 'Employee Benefits', 5),
      acct('sm', 'Sales', 'Retirement Match', '6115', '401(k) Employer Match', 2),
      acct('sm', 'Sales', 'Severance', '6125', 'Severance', 0),
      acct('rd', 'Engineering', 'Salaries and Wages', '6100', 'Base Salaries', 75),
      acct('rd', 'Product', 'Salaries and Wages', '6100', 'Base Salaries', 25),
      acct('rd', 'Engineering', 'Software', '6400', 'Software Tools', 10),
      acct('rd', 'Engineering', 'Software', '6420', 'Data Warehouse', 30),
    ],
    cogs_vendors: [
      { department: 'Engineering', account_number: '5000', vendor_id: 'V1', vendor_name: 'AWS', share: 2 / 3 },
      { department: 'Engineering', account_number: '5000', vendor_id: 'V2', vendor_name: 'Datadog', share: 1 / 3 },
    ],
  },
  PL_DEPTS: [
    { key: 'sales', isLine: 'sm', sections: [{ key: 's', hcKey: 'sales', glDepts: ['Sales'], lines: [
      { k: 'w', from: 'hc_wages' }, { k: 'b', from: 'hc_benefits' }, { k: 'v', from: 'hc_severance' }] }] },
    { key: 'rd', isLine: 'rd', sections: [{ key: 'r', hcKey: 'rd', glDepts: ['Engineering', 'Product'], lines: [
      { k: 'w', from: 'hc_wages' }, { k: 't', from: 'gl', glType: 'Software' }] }] },
    { key: 'ga', isLine: 'ga', sections: [{ key: 'g', hcKey: 'ga', glDepts: ['Support'], lines: [{ k: 'w', from: 'hc_wages' }] }] },
  ],
  HC_DEPTS: [{ key: 'sales', fromSales: true }, { key: 'rd' }, { key: 'ga' }],
  computeDeptPl: () => ({ [P]: { depts: {
    sales: { sections: { s: { lines: { w: 100, b: 20, v: 8 } } } },
    rd: { sections: { r: { lines: { w: 200, t: 40 } } } },
    ga: { sections: { g: { lines: { w: 15 } } } },
  }, cogsPeople: { labor: { Support: 25 }, sbc: {} } } }),
  computeHcPlan: () => ({ [P]: {
    deptPay: {
      Sales: pay({ wages: 100, payrollTax: 9, benefits: 7, k401: 4, severance: 8 }),
      Engineering: pay({ wages: 150 }), Product: pay({ wages: 50 }), Support: pay({ wages: 40 }),
    }, headsTotal: 6,
    teams: {
      sales: { Sales: { bop: 2, hires: 1, exits: 1, ending: 2 } },
      rd: { Engineering: { bop: 2, hires: 0, exits: 0, ending: 2 }, Product: { bop: 1, hires: 0, exits: 0, ending: 1 } },
      ga: { Support: { bop: 1, hires: 0, exits: 0, ending: 1 } },
    },
  } }),
  computeIsPlan: () => ({ [P]: { revenue: 1000, sub: 900, impl: 20, recSvc: 80, cogs: 100.01, cogsOther: 75.01, sm: 128, rd: 240, ga: 15, da: 30, interest: 10, tax: 50 } }),
  computeGtmPlan: () => ({ [P]: { mqls: 1 } }),
  gtmDataFlags: () => ['October is not loaded.'],
  isPlanDrivers: () => ({ missing: [] }),
};
vm.createContext(ctx);
const names = ['plCogsIsPeople', 'plDeptPay', 'hcTeamHeads', 'hcHireTeams', 'budgetSpread', 'budgetLineParts', 'budgetPostings', 'budgetVendorSplit',
  'budgetGlDetailRows', 'budgetOnStaff', 'budgetQuotaLines', 'budgetQuotaRows', 'budgetRequisitionRows', 'budgetHeadcountRows',
  'budgetSaveProblems'];
const payTypes = be.match(/const BUDGET_PAY_TYPES = .*?;/)[0];
vm.runInContext(`${payTypes}\n${names.map(fnSource).join('\n')}\nObject.assign(this, { ${names.join(', ')} });`, ctx);

console.log('accounts');
const detail = ctx.budgetGlDetailRows('v', 'o', '2026-09');
const pick = (line, dept, number) => detail.filter(r => r.line_type === line && r.department === dept && r.account_number === number);
const amt = (...a) => Math.round(pick(...a).reduce((t, r) => t + r.amount, 0) * 100) / 100;
check('revenue is split and negative, as in the ledger', amt('revenue', 'Revenue', '4000') === -900
  && amt('revenue', 'Revenue', '4100') === -20 && amt('revenue', 'Revenue', '4200') === -80);
check('tax is saved', amt('tax', 'Finance', '7200') === 50);
check('benefits land on payroll taxes, benefits and 401(k)', amt('sm', 'Sales', '6110') === 9
  && amt('sm', 'Sales', '6120') === 7 && amt('sm', 'Sales', '6115') === 4);
check('an account with no run-rate still takes its planned amount', amt('sm', 'Sales', '6125') === 8);
check('pay goes to the department its people are in', amt('rd', 'Engineering', '6100') === 150 && amt('rd', 'Product', '6100') === 50);
check('one expense type splits over its accounts', amt('rd', 'Engineering', '6400') === 10 && amt('rd', 'Engineering', '6420') === 30);

console.log('cost of revenue by vendor');
const hosting = pick('cogs', 'Engineering', '5000');
check('each vendor has its own row', hosting.map(r => r.vendor_name).join() === 'AWS,Datadog' && hosting.every(r => r.vendor_id));
check('cost of revenue adds up to the cent',
  Math.round(detail.filter(r => r.line_type === 'cogs').reduce((t, r) => t + r.amount, 0) * 100) === 10001);
check('labor has no vendor', pick('cogs', 'Support', '5010').length === 1 && !pick('cogs', 'Support', '5010')[0].vendor_name);
check('a person is paid once across cost of revenue and operating expense', amt('cogs', 'Support', '5010') === 25 && amt('ga', 'Support', '6100') === 15);

console.log('headcount');
const seller = { emp: { name: 'Ada', hire: '2025-01-01' }, empId: 'E1', id: 'E1', team: 'Sales', role: 'Account Executive', region: 'West' };
const seat = { empId: 'BEMP-27001', id: 'BREQ-0001', seatKey: 'sales:Sales:0', team: 'Sales', role: 'Account Executive', region: 'East', start: '2027-01-01' };
ctx.STATE.hcReqs = [
  { id: 'BREQ-0001', dept: 'sales', heads: 1, start: '2027-01-01', role: 'Account Executive', region: 'East', source: 'sales', seatKey: 'sales:Sales:0', salary: 100000 },
  { id: 'BREQ-0002', dept: 'rd', heads: 2, start: '2027-01-01', salary: 150000 },
];
const reqs = ctx.budgetRequisitionRows('v', 'o', '2026-09', [seller, seat]);
const quotaLines = ctx.budgetQuotaLines([seller, seat]);
const quotas = ctx.budgetQuotaRows('v', 'o', '2026-09', quotaLines);
const heads = ctx.budgetHeadcountRows('v', 'o', '2026-09', detail, quotaLines, reqs);
check('heads come from the plan by department', heads.map(r => r.department + r.headcount_ending).join() === 'Sales2,Engineering2,Product1,Support1');
check('hires, exits and pay are on the row', heads[0].new_hires === 1 && heads[0].attrition === 1 && heads[0].monthly_cash_payroll_cost === 128
  && heads[3].monthly_cash_payroll_cost === 40);
check('quota on the row is what its people carry', heads[0].quota_capacity_arr === 1800000 && heads[0].ramped_quota_capacity_arr === 1500000
  && heads[1].quota_capacity_arr === 0);
check('a planned seller has a quota under the budget employee number', quotas.map(r => r.employee_id + ' ' + r.quota_status + ' ' + r.monthly_quota_arr).join()
  === 'E1 Filled 100000,BEMP-27001 Open Req 50000', JSON.stringify(quotas));
check('every seat has a requisition row', reqs.map(r => r.req_id).join() === 'BREQ-0001,BREQ-0002,BREQ-0002-2' && heads[0].open_requisitions === 1);
check('a frozen seat is on hold and names no hire', reqs[1].status === 'On hold' && reqs[1].approved_flag === 'No' && !reqs[1].source
  && reqs[0].source.startsWith('BEMP-27001'));
const split = ctx.hcHireTeams('rd', [{ team: 'Engineering', heads: 6 }, { team: 'Product', heads: 2 }], { Engineering: 6, Product: 2 }, 4);
check('new hires keep the department mix', split.Engineering === 3 && split.Product === 1, JSON.stringify(split));

console.log('a save that does not add up stops');
const net = 1000 - 100.01 - 128 - 240 - 15 - 30 - 10 - 50;
const tables = (rows) => ({
  budget_income_statement: [{ period: P, revenue: 1000, cost_of_revenue: 100.01, sales_and_marketing: 128, research_and_development: 240,
    general_and_administrative: 15, depreciation_and_amortization: 30, interest_expense: 10, tax_expense: 50, net_income: net }],
  budget_cash_flow_statement: [{ period: P, ending_cash: 5 }], budget_balance_sheet: [{ period: P, cash: 5 }],
  budget_headcount_plan: heads, budget_gl_detail: rows, budget_sales_quotas: quotas,
  budget_employees: [1, 2, 3, 4, 5, 6].map(i => ({ employee_id: 'E' + i, hire_date: '2025-01-01', termination_date: '' })),
});
check('a budget that adds up has nothing to report', ctx.budgetSaveProblems(tables(detail)).length === 0,
  ctx.budgetSaveProblems(tables(detail)).join(' '));
check('a missing account names its line',
  ctx.budgetSaveProblems(tables(detail.filter(r => r.account_number !== '6420'))).some(t => t.includes('Jan 2027 Research & Development: accounts are $30 below')));
check('pay booked twice stops the save',
  ctx.budgetSaveProblems(tables([...detail, { ...pick('cogs', 'Support', '5010')[0], amount: 40 }]))
    .some(t => t === 'Jan 2027 Support: pay in the accounts is $40 above the Headcount tab.'));
check('headcount must equal the plan',
  ctx.budgetSaveProblems({ ...tables(detail), budget_headcount_plan: heads.slice(1) }).some(t => t.includes('headcount by department is 4 and the plan is 6')));
check('the people list must equal the plan',
  ctx.budgetSaveProblems({ ...tables(detail), budget_employees: tables(detail).budget_employees.slice(1) }).some(t => t.includes('the people list has 5 and the plan is 6')));
check('quota by person must equal the Sales tab',
  ctx.budgetSaveProblems({ ...tables(detail), budget_sales_quotas: quotas.slice(1) }).some(t => t.includes('quota by person is $25,000 and the Sales tab is $125,000')));
ctx.computeGtmPlan = () => ({ [P]: { mqls: null } });
check('unplanned program spend is not saved as $0',
  ctx.budgetSaveProblems(tables(detail)).some(t => t.includes('Marketing program spend is not planned') && t.includes('October is not loaded.')));
check('save, load and download all check first', (be.match(/budgetTablesReady\(/g) || []).length === 4);

if (failed) {
  console.error(`\n${failed} budget export check(s) failed`);
  process.exit(1);
}
console.log('\nall budget export checks passed');
