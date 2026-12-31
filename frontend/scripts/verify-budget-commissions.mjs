/**
 * Budget commissions: the comp plan's rate for each budget month, renewals on the renewal schedule, and a December
 * opening that amortizes to the balance sheet. The comp plan decides every term; onboarding answers are only checked
 * against it. A payout file sets no rate and no basis.
 *
 * Usage: node scripts/verify-budget-commissions.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
const be = fs.readFileSync(path.join(root, 'public/budget-engine/index.html'), 'utf8').replace(/\r\n/g, '\n');

let failed = 0;
function check(name, ok, detail = '') {
  if (ok) console.log(`  ok  ${name}`);
  else {
    failed += 1;
    console.error(`  FAIL ${name}${detail ? ` — ${detail}` : ''}`);
  }
}
const near = (a, b) => Math.abs(a - b) < 0.005;

function fn(name) {
  const start = be.indexOf(`function ${name}(`);
  if (start < 0) throw new Error(`${name} not found`);
  let depth = 0;
  for (let i = be.indexOf('{', be.indexOf(')', start)); i < be.length; i += 1) {
    if (be[i] === '{') depth += 1;
    else if (be[i] === '}' && --depth === 0) return be.slice(start, i + 1);
  }
  throw new Error(`${name} does not close`);
}
const shared = fs.readFileSync(path.join(root, 'public/shared/smpl-commission-policy.js'), 'utf8');
const code = ['const window = globalThis;', shared, 'const SMPLCommissionPolicy = window.SMPLCommissionPolicy;',
  ...['commissionPolicy', 'commissionTermsAt', 'renewalShareOfBop', 'tiesWithinACent', 'computeCommissionPlan',
    'buildBudgetCommissionRows'].map(fn)].join('\n').replace('const SMPLCommissionPolicy = window.SMPLCommissionPolicy;', '');

const plan = (kind, rate, from = null, extra = {}) => ({
  plan_id: `PLAN-${kind}`, opportunity_type: kind, base_commission_rate: rate, effective_from: from,
  capitalize: kind !== 'renewal', amortization_months: kind === 'renewal' ? 0 : 60, payout_lag_months: 0,
  capitalize_payroll_taxes: false, ...extra,
});
const answers = {
  '7.14': 'capitalized', '7.15': '60', '7.16': '60', '7.17': 'expensed', '7.18': 'month_of_booking', '7.19': 'expensed',
  '7.21': 'full_amount', '7.22': 'full_amount', '7.23': 'new_business_rate', '7.24': 'all_expansion',
};
/** The three plans with the new business and expansion terms changed. */
const planned = (extra, renewal = {}) => [plan('new_business', 0.10, null, extra), plan('expansion', 0.06, null, extra), plan('renewal', 0.0026, null, renewal)];
const inputs = over => ({
  plans: [plan('new_business', 0.10), plan('expansion', 0.06), plan('renewal', 0.0026)], missing: [], checks: [],
  plan_schedule: [plan('new_business', 0.10), plan('expansion', 0.06), plan('renewal', 0.0026)],
  policy: { answers, answered: true, gate_resolved: true, checks: [] },
  returns: { answers, history: { reactivation: {}, expansion: {} }, loaded_practice: null, checks: [] },
  clawbacks: { answers: {}, checks: [] },
  renewal_base: { '2026-11': 60, '2026-12': 80 },
  opening: { balance: 1200, current_portion: 240, noncurrent_portion: 960, amortization_months: [60],
    runoff: Array.from({ length: 60 }, (_, i) => ({ period: `${2027 + Math.floor(i / 12)}-${String(i % 12 + 1).padStart(2, '0')}`, amortization: 20 })) },
  ...over,
});
function run(over = {}) {
  const ctx = { INPUTS: inputs(over) };
  vm.runInNewContext(`const COMMISSION_INPUTS = INPUTS, COMMISSION_INPUTS_STATE = 'ok', BUDGET_YEAR = 2027;
    const BUD_P = Array.from({ length: 12 }, (_, i) => '2027-' + String(i + 1).padStart(2, '0'));
    const fmtM = v => '$' + v;
    function bsBopLock() { return { dc_current: 240, dc_noncurrent: 960 }; }
    function hcPayrollRates() { return { taxRate: 0.08 }; }
    function getHistRow(p) { return { '2026-11': { bop: 1000 }, '2026-12': { bop: 1000 } }[p] || null; }
    function computeBudgetArr() { return Object.fromEntries(BUD_P.map(p => [p, { nb: 1000, exp: 500, react: 0, bop: 10000 }])); }
    ${code}
    this.plan = computeCommissionPlan(); this.row = SMPLCommissionPolicy.rowValues(this.plan.months['2027-01']); this.rows = buildBudgetCommissionRows('v', 'o', '2026-12');`, ctx);
  return ctx;
}

console.log('rates are the comp plan');
{
  const { plan: c } = run();
  const m = c.months['2027-01'];
  check('new business and expansion at the plan rates', near(m.earned.nb, 100) && near(m.earned.exp, 30), JSON.stringify(m.earned));
  check('renewals are the renewal schedule share of beginning ARR at the plan rate', near(m.earned.ren, 10000 * 0.07 * 0.0026), String(m.earned.ren));
  check('no warnings', c.policy.warnings.length === 0, c.policy.warnings.join(' | '));
  check('the opening runs off and ties to the balance sheet', near(m.amortOpen, 20) && near(c.tie.diff, 0));
  const { row: r } = run();
  check('Sales and Customer Success add to earned, paid and expense', near(r.earnedSales + r.earnedCs, r.earnedTot)
    && near(r.paidSales + r.paidCs, r.payouts) && near(r.expSales + r.expCs, r.expense) && near(r.earnedCs, m.earned.ren));
  check('payroll tax is the policy rate on commissions paid and is outside commission expense', near(r.tax, 0.08 * r.payouts) && near(m.taxExpensed, r.tax) && near(m.payout_check, 0));
  const cap = run({ plan_schedule: planned({ capitalize_payroll_taxes: true }) }).plan.months['2027-01'];
  check('payroll tax the comp plan capitalizes is in the roll-forward and only the rest is in payroll taxes', near(cap.capitalized, 130 * 1.08) && near(cap.taxExpensed, 0.08 * m.earned.ren) && near(cap.payout_check, 0));
  check('deferred commissions roll', near(m.dcEnd, 1200 + 130 - 20 - 130 / 60), String(m.dcEnd));
}
{
  const practice = { payouts: 9, commission: 999, paid_on_full_amount: true, paid_above_prior_arr: false, rate_type: 'expansion' };
  const paid = run({ rates: { new_business: { rate: 0.5 }, expansion: { rate: 0.5 } }, returns: { answers, history: { reactivation: {}, expansion: {} }, loaded_practice: practice, checks: [] } });
  check('payout rates are not read', near(paid.plan.months['2027-01'].earned.nb, 100) && near(paid.plan.months['2027-01'].earned.exp, 30));
}

console.log('a new plan starts in its month');
{
  const { plan: c, rows } = run({ plan_schedule: [plan('new_business', 0.10), plan('new_business', 0.12, '2027-07', { plan_id: 'PLAN-MID' }), plan('expansion', 0.06), plan('renewal', 0.0026)] });
  check('June is the old rate and July the new one', near(c.months['2027-06'].earned.nb, 100) && near(c.months['2027-07'].earned.nb, 120));
  const july = rows.budget_commission_schedule.find(r => r.period === '2027-07' && r.commission_base_arr === 1000);
  check('the saved row names that plan and rate', july && july.plan_id === 'PLAN-MID' && july.commission_rate === 0.12, JSON.stringify(july));
}

console.log('a gap is named, never filled');
{
  const { plan: c, rows } = run({ plan_schedule: [plan('new_business', 0.10, '2027-03'), plan('expansion', 0.06), plan('renewal', 0.0026)] });
  check('months before the plan starts are named', c.policy.warnings.some(w => /new business commission plan covers 2027-01, 2027-02;/.test(w)), c.policy.warnings.join(' | '));
  check('those months have no commission and no row', c.months['2027-02'].earned.nb === 0 && !rows.budget_commission_schedule.some(r => r.period === '2027-02' && r.plan_id === 'PLAN-new_business'));
}
{
  const { plan: c } = run({ renewal_base: {} });
  check('no renewal schedule is named', c.policy.warnings.some(w => /No renewal schedule is loaded/.test(w)) && c.months['2027-01'].earned.ren === 0);
}

console.log('the comp plan runs and the onboarding answers are checked');
{
  const other = { ...answers, '7.14': 'expensed', '7.15': '36', '7.17': 'not_paid', '7.18': 'month_after_booking', '7.19': 'capitalized' };
  const base = run().plan;
  const { plan: c } = run({ policy: { answers: other, answered: true, gate_resolved: true, checks: [] } });
  check('answers that disagree change no number', JSON.stringify(c.months) === JSON.stringify(base.months));
  check('each disagreement is named', ['7.14', '7.15', '7.17', '7.18', '7.19'].every(q => c.policy.warnings.some(w => w.startsWith(q + ' says ') && w.endsWith('The comp plan is used.'))), c.policy.warnings.join(' | '));
  const { plan: silent } = run({ policy: { answers: {}, answered: false, gate_resolved: false, unresolved_questions: ['7.14'], checks: [] } });
  check('unanswered questions change no number and are noted', JSON.stringify(silent.months) === JSON.stringify(base.months) && silent.policy.warnings.length === 0 && silent.policy.notes.some(w => /7\.14 is unanswered/.test(w)), silent.policy.warnings.join(' | '));
}
for (const [term, name] of [['capitalize', 'capitalize or expense'], ['amortization_months', 'amortization months'], ['payout_lag_months', 'payout delay'], ['capitalize_payroll_taxes', 'payroll tax treatment'], ['base_commission_rate', 'rate']]) {
  const { plan: c, rows } = run({ plan_schedule: [plan('new_business', 0.10, null, { [term]: null }), plan('expansion', 0.06), plan('renewal', 0.0026)] });
  check(`a plan with no ${name} is named and left out`, c.policy.warnings.some(w => w === `The new business comp plan has no ${name} for 2027; those commissions are not in the plan.`)
    && c.months['2027-01'].earned.nb === 0 && near(c.months['2027-01'].earned.exp, 30) && !rows.budget_commission_schedule.some(r => r.plan_id === 'PLAN-new_business'), c.policy.warnings.join(' | '));
}
{
  const { plan: c } = run({ plan_schedule: planned({ payout_lag_months: 1 }, { payout_lag_months: 1 }) });
  const jan = c.months['2027-01'], feb = c.months['2027-02'];
  check('a payout delay in the plan accrues, then pays', jan.payouts === 0 && near(jan.accruedEnd, jan.earnedTot) && near(feb.payouts, jan.earnedTot) && near(feb.accruedEnd, feb.earnedTot)
    && Object.values(c.months).every(m => near(m.payout_check, 0)) && c.policy.warnings.some(w => /no accrued commissions line/.test(w)));
  const { plan: r, rows } = run({ plan_schedule: planned({}, { capitalize: true, amortization_months: 12 }) });
  const m = r.months['2027-01'];
  check('a renewal the plan capitalizes is spread and expensed to Customer Success', near(m.expRen, m.earned.ren / 12) && near(m.capitalized, 130 + m.earned.ren) && near(m.payout_check, 0)
    && rows.budget_commission_schedule.some(x => x.plan_id === 'PLAN-renewal' && x.capitalize === 'Y' && x.amortization_months === 12)
    && near(rows.budget_deferred_commissions_rollforward[0].expensed_commissions, 0));
}

console.log('page text');
check('no payout wording on the roll', !/capitalized payouts|trailing 12 months of the loaded commission payouts|loaded cohorts/.test(be));
check('the page sends the forecast on screen', /commission-plan-inputs[\s\S]{0,300}forecast_version_id=/.test(be));

if (failed) {
  console.error(`\n${failed} check(s) failed`);
  process.exit(1);
}
console.log('\nbudget commissions ok');
