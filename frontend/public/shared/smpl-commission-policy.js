/**
 * Commissions, in one place for the Budget and Forecast engines. The comp plan runs the calculation: rate, capitalize or
 * expense, months, payout delay and payroll tax (``terms``), and the roll-forward both engines use (``roll``). Onboarding
 * 7.14–7.19 are checked against the plan and never change it. Which ARR earns commission is onboarding 7.21–7.24.
 */
(function (global) {
  'use strict';

  const RETURN_BASIS_LABEL = {
    above_prior_arr: 'only on ARR above the customer’s ARR before leaving',
    full_amount: 'on all returned ARR',
    not_paid: 'not paid',
  };

  /**
   * Share of planned reactivation and expansion ARR that earns commission, and at which rate (7.21–7.24).
   * The plan has one reactivation line, so customers back after cancelling (7.21) and after a pause (7.22)
   * must be paid alike for it to be computed. "Above prior level" shares are measured from the loaded customer ARR history (CRM
   * opportunities when it isn't loaded); when they
   * can't be measured the commission is left out of the plan and named, never assumed.
   */
  function returnsPolicy(inp, warnings, notes) {
    const r = inp.returns || {};
    const a = r.answers || {};
    const hist = r.history || {};
    const react = hist.reactivation || {};
    const fromHistory = hist.source === 'customer_arr_history';
    const span = !hist.from ? 'the loaded opportunities'
      : fromHistory ? `the customer ARR history ${hist.from}–${hist.to}` : `${hist.from}–${hist.to} opportunities`;
    const departure = fromHistory ? 'churn or pause' : 'churn';
    const pct1 = v => (v * 100).toFixed(1) + '%';
    const words = v => String(v).replace(/_/g, ' ');
    const out = {
      basis: null, reactShare: null, reactRate: null, reactReason: null,
      expBasis: a['7.24'] || null, expShare: 1, expReason: null,
    };
    (r.checks || []).filter(c => c.status === 'conflict').forEach(c => {
      warnings.push(`Policy check conflict (${c.questions}): ${c.finding}.`);
    });

    const w = a['7.21'], s = a['7.22'];
    if (w && s && w !== s) {
      out.reactReason = `customers back after cancelling (7.21: ${words(w)}) and after a pause (7.22: ${words(s)}) are paid differently, and the plan has one reactivation line with no cancel/pause split`;
    } else if (w || s) {
      out.basis = w && s ? w : null;
      if (!out.basis) out.reactReason = `${w ? '7.22 (back after a pause)' : '7.21 (back after cancelling)'} is unanswered, and the plan can’t split reactivation between customers back after cancelling and after a pause`;
    } else {
      out.reactReason = '7.21–7.22 are unanswered';
    }

    if (out.basis === 'not_paid') out.reactShare = 0;
    else if (out.basis === 'full_amount') out.reactShare = 1;
    else if (out.basis === 'above_prior_arr') {
      if (react.above_baseline_share != null) {
        out.reactShare = react.above_baseline_share;
        notes.push(`Reactivation earns commission on ${pct1(out.reactShare)} of returned ARR: the share above customers’ ARR before leaving in ${span} (${react.with_departure} of ${react.count} returns have a recorded ${departure}).`);
      } else {
        out.reactReason = `no returned customer in ${span} has a recorded ${departure} to measure ARR above their prior level (${react.count || 0} returns, none with a prior departure)`;
      }
    }
    if (out.reactShare > 0) {
      const ra = a['7.23'];
      out.reactRate = ra === 'expansion_rate' ? 'expansion' : ra === 'new_business_rate' ? 'new_business' : null;
      if (!out.reactRate) {
        out.reactShare = null;
        out.reactReason = '7.23 (rate on customers back after cancelling or a pause) is unanswered';
      }
    }
    if (out.expBasis === 'above_prior_level') {
      const sh = hist.expansion && hist.expansion.above_prior_level_share;
      if (sh != null) {
        out.expShare = sh;
        notes.push(`Expansion earns commission on ${pct1(sh)} of expansion ARR: the share above customers’ level before their contractions in ${span}. Contractions before ${hist.from} are not loaded, so this share is an upper bound.`);
      } else {
        out.expShare = null;
        out.expReason = `no expansion bookings in ${span} to measure the share above customers’ prior level`;
      }
    } else if (!out.expBasis) {
      notes.push('7.24 unanswered: expansion earns commission on all expansion ARR.');
    }
    return out;
  }

  /** The comp plan in force for one deal type and month: the latest start date on or before it. No start date covers every month. */
  function planAt(schedule, kind, p) {
    const rows = (schedule || []).filter(r => r.opportunity_type === kind && (!r.effective_from || r.effective_from <= p));
    rows.sort((a, b) => String(b.effective_from || '').localeCompare(String(a.effective_from || '')));
    return rows[0] || null;
  }

  const pct = v => (v == null ? '—' : (v * 100).toFixed(2) + '%');
  const KINDS = [['new_business', 'nb'], ['expansion', 'exp'], ['renewal', 'ren']];
  const kindName = kind => kind.replace(/_/g, ' ');
  const monthsAfter = n => (n ? `${n} month${n === 1 ? '' : 's'} after booking` : 'in the month of booking');

  /** One deal type's comp plan terms in one month. ``missing`` names what the plan leaves blank; nothing is assumed for it. */
  function terms(schedule, kind, p) {
    const plan = planAt(schedule, kind, p);
    const num = v => (v == null || v === '' ? null : Number(v));
    const out = {
      plan, rate: plan ? num(plan.base_commission_rate) : null, capitalize: plan ? plan.capitalize : null,
      months: plan ? num(plan.amortization_months) : null, lag: plan ? num(plan.payout_lag_months) : null,
      taxCapitalized: !!plan && plan.capitalize === true && plan.capitalize_payroll_taxes === true, missing: [],
    };
    if (!plan) return out;
    if (out.rate == null) out.missing.push('rate');
    if (out.capitalize == null) out.missing.push('capitalize or expense');
    if (out.capitalize && !(out.months > 0)) out.missing.push('amortization months');
    if (out.lag == null) out.missing.push('payout delay');
    if (out.capitalize && plan.capitalize_payroll_taxes == null) out.missing.push('payroll tax treatment');
    return out;
  }

  /**
   * Commissions by month from the comp plan. Earned is ARR × the plan's rate that month, and is paid after the plan's
   * payout delay. A capitalized deal is spread straight-line over the plan's months, 1/n in the month earned, and its
   * payroll tax goes with it when the plan says so. Past deals run off on the opening schedule.
   * ``base[p]`` is {nb, exp, react, ren} ARR. ``opening`` is {balance, runoff, accrued}; an accrual is paid evenly over the
   * delay. ``gaps`` names each deal type the plan does not cover or leaves blank; that deal type is left out of the months.
   */
  function roll(o) {
    const { schedule, periods, returns: ret, opening } = o;
    const taxRate = o.taxRate || 0;
    const n = periods.length;
    const out = { months: {}, gaps: [], delayed: false, taxCapitalized: false };
    const gapMonths = {};
    const all = periods.map(p => Object.fromEntries(KINDS.map(([kind]) => {
      const t = terms(schedule, kind, p);
      const renews = kind !== 'renewal' || (schedule || []).some(r => r.opportunity_type === 'renewal');
      const say = !t.plan ? (renews ? `No ${kindName(kind)} commission plan covers` : null)
        : t.missing.length ? `The ${kindName(kind)} comp plan has no ${t.missing.join(', ')} for` : null;
      if (say) (gapMonths[say] = gapMonths[say] || []).push(p);
      return [kind, t.plan && !t.missing.length ? t : null];
    })));
    out.gaps = Object.keys(gapMonths).map(say => {
      const months = gapMonths[say];
      return `${say} ${months.length === 12 && n === 12 ? periods[0].slice(0, 4) : months.join(', ')}`;
    });

    const blank = () => ({ nb: 0, exp: 0, ren: 0 });
    const earned = [], paid = periods.map(() => ({ ...blank(), open: 0 })), cohorts = [];
    const capitalized = new Array(n).fill(0), capitalizedTax = new Array(n).fill(0), taxedPaid = new Array(n).fill(0);
    const expensed = periods.map(blank);
    let delay = 0;
    periods.forEach((p, i) => {
      const b = o.base[p] || {};
      const react = ret.reactShare != null ? (b.react || 0) * ret.reactShare : 0;
      const bases = {
        nb: (b.nb || 0) + (ret.reactRate === 'new_business' ? react : 0),
        exp: (ret.expShare != null ? (b.exp || 0) * ret.expShare : 0) + (ret.reactRate === 'expansion' ? react : 0),
        ren: b.ren || 0,
      };
      const e = { nbBase: bases.nb, expBase: bases.exp, renBase: bases.ren, reactBase: react, react: 0 };
      KINDS.forEach(([kind, k]) => {
        const t = all[i][kind];
        const amount = t ? bases[k] * t.rate : 0;
        e[k] = amount;
        if (!t) return;
        if (ret.reactRate === kind) e.react = react * t.rate;
        const cs = kind === 'renewal';
        if (t.capitalize) {
          cohorts.push({ start: i, amount, months: t.months, cs });
          capitalized[i] += amount;
        } else expensed[i][k] = amount;
        if (t.lag) { out.delayed = true; if (i === 0) delay = Math.max(delay, t.lag); }
        if (t.taxCapitalized) out.taxCapitalized = true;
        const j = i + t.lag;
        if (j >= n) return;
        paid[j][k] += amount;
        if (t.taxCapitalized) {
          const tax = amount * taxRate;
          cohorts.push({ start: j, amount: tax, months: t.months, cs });
          capitalized[j] += tax;
          capitalizedTax[j] += tax;
        } else taxedPaid[j] += amount;
      });
      earned.push(e);
    });
    const accruedOpen = opening.accrued || 0;
    for (let j = 0; j < Math.min(delay, n); j++) {
      paid[j].open = accruedOpen / delay;
      taxedPaid[j] += paid[j].open;
    }

    const runoff = opening.runoff || [];
    const runoffBy = {};
    runoff.forEach(r => { runoffBy[r.period] = Number(r.amortization) || 0; });
    const share = (co, k) => (k >= co.start && k < co.start + co.months ? co.amount / co.months : 0);
    let dc = opening.balance || 0, accrued = accruedOpen;
    periods.forEach((p, j) => {
      const e = earned[j], pd = paid[j], x = expensed[j];
      const amortOpen = runoffBy[p] || 0;
      const amortPlan = cohorts.reduce((s, co) => s + share(co, j), 0);
      const amortCs = cohorts.reduce((s, co) => s + (co.cs ? share(co, j) : 0), 0);
      const amort = amortOpen + amortPlan;
      const dcBeg = dc, accruedBeg = accrued;
      dc = dcBeg + capitalized[j] - amort;
      let next12 = runoff.filter(r => r.period > p).slice(0, 12).reduce((s, r) => s + (Number(r.amortization) || 0), 0);
      cohorts.forEach(co => {
        if (co.start > j) return;
        for (let k = j + 1; k <= j + 12; k++) next12 += share(co, k);
      });
      const dcCurrent = Math.min(dc, next12);
      const earnedTot = e.nb + e.exp + e.ren;
      const payouts = pd.nb + pd.exp + pd.ren + pd.open;
      accrued = accruedBeg + earnedTot - payouts;
      const expensedNewExp = x.nb + x.exp;
      const expNewExp = amort - amortCs + expensedNewExp;
      const expRen = x.ren + amortCs;
      const expense = expNewExp + expRen;
      out.months[p] = {
        earned: e, paid: pd, earnedTot, payouts, taxedPaid: taxedPaid[j],
        capitalized: capitalized[j], capitalizedTax: capitalizedTax[j], amortOpen, amortPlan, amort,
        expensedNewExp, expensedRen: x.ren, expNewExp, expRen, expense, taxExpensed: taxedPaid[j] * taxRate,
        dcBeg, dcEnd: dc, dcCurrent, dcNoncurrent: dc - dcCurrent, accruedBeg, accruedEnd: accrued,
        chg_dc: dcBeg - dc, chg_accrued: accrued - accruedBeg,
        payout_check: payouts + capitalizedTax[j] - (expense + (dc - dcBeg) - (accrued - accruedBeg)),
      };
    });
    return out;
  }

  /** One month of ``roll`` in the rows of the commission table, Sales and Customer Success apart. */
  function rowValues(x) {
    return {
      earnedNb: x.earned.nb, earnedExp: x.earned.exp, earnedReact: x.earned.react,
      earnedSales: x.earned.nb + x.earned.exp, earnedCs: x.earned.ren, earnedTot: x.earnedTot,
      paidSales: x.payouts - x.paid.ren, paidCs: x.paid.ren, payouts: x.payouts,
      dcBeg: x.dcBeg, capitalized: x.capitalized, amortPast: -x.amortOpen, amortNew: -x.amortPlan,
      dcEnd: x.dcEnd, dcCurrent: x.dcCurrent, dcNoncurrent: x.dcNoncurrent,
      amort: x.amort, expensedNew: x.expensedNewExp, expSales: x.expNewExp, expCs: x.expRen,
      expense: x.expense, accruedEnd: x.accruedEnd, tax: x.taxExpensed,
    };
  }

  /** Where onboarding 7.14–7.19 and the comp plan disagree in month ``p``. The plan is used either way. */
  function answerConflicts(inp, p) {
    const a = (inp && inp.policy && inp.policy.answers) || {};
    const of = kind => terms(inp && inp.plan_schedule, kind, p);
    const nb = of('new_business'), exp = of('expansion'), ren = of('renewal');
    const out = [];
    const treated = t => (t.capitalize ? 'capitalized' : 'expensed');
    const say = (q, answer, plan) => out.push(`${q} says ${String(answer).replace(/_/g, ' ')}; the comp plan says ${plan}`);
    [[nb, 'new business', '7.15'], [exp, 'expansion', '7.16']].forEach(([t, name, q]) => {
      if (!t.plan) return;
      if (a['7.14'] === 'no_commissions') say('7.14', 'no commissions', `${name} earns ${pct(t.rate)}`);
      else if (a['7.14'] && t.capitalize != null && a['7.14'] !== treated(t)) say('7.14', a['7.14'], `${name} is ${treated(t)}`);
      if (t.capitalize && t.months && /^\d+$/.test(String(a[q] || '')) && Number(a[q]) !== t.months) say(q, a[q] + ' months', `${t.months} months`);
    });
    const r = a['7.17'];
    if (r === 'not_paid' && ren.plan) say('7.17', 'renewals are not paid', `they earn ${pct(ren.rate)}`);
    else if (r && r !== 'not_paid' && !ren.plan) say('7.17', 'renewals are ' + r, 'nothing about renewals');
    else if (r && r !== 'not_paid' && ren.capitalize != null && r !== treated(ren)) say('7.17', 'renewals are ' + r, `they are ${treated(ren)}`);
    const lag = [nb, exp, ren].map(t => t.lag).find(v => v != null);
    const fits = { month_of_booking: v => v === 0, month_after_booking: v => v === 1, quarter_after_booking: v => v >= 1 && v <= 3, on_customer_payment: v => v >= 1 }[a['7.18']];
    if (fits && lag != null && !fits(lag)) say('7.18', 'paid ' + a['7.18'], 'paid ' + monthsAfter(lag));
    const tax = [nb, exp].find(t => t.capitalize && t.plan.capitalize_payroll_taxes != null);
    if (a['7.19'] && tax && (a['7.19'] === 'capitalized') !== tax.taxCapitalized) say('7.19', 'payroll tax is ' + a['7.19'], `it is ${tax.taxCapitalized ? 'capitalized' : 'expensed'}`);
    return out;
  }

  /** A plan term in words for the months shown, or each version with the month it starts. */
  function termText(schedule, kind, periods, word) {
    const steps = [];
    periods.forEach(p => {
      const t = terms(schedule, kind, p);
      const s = !t.plan ? (kind === 'renewal' ? 'none' : 'no comp plan') : t.missing.length ? 'not in the comp plan: ' + t.missing.join(', ') : word(t);
      if (!steps.length || steps[steps.length - 1].s !== s) steps.push({ p, s });
    });
    return steps.map((x, i) => x.s + (i ? ' from ' + x.p : '')).join(', then ');
  }

  /** One rate for the months shown, or each rate with the month it starts. */
  function rateText(schedule, kind, periods) {
    const steps = [];
    periods.forEach(p => {
      const plan = planAt(schedule, kind, p);
      const r = plan && plan.base_commission_rate != null ? Number(plan.base_commission_rate) : null;
      if (!steps.length || steps[steps.length - 1].r !== r) steps.push({ p, r });
    });
    return steps.map((s, i) => pct(s.r) + (steps.length > 1 ? (i ? ' from ' + s.p : ' to start') : '')).join(', ');
  }

  function historyBehindShares(hist, react, exp, money) {
    const expansion = `expansion ${money(exp.arr || 0)}, of which ${money(exp.above_prior_level_arr || 0)} above customers’ prior level`;
    if (hist.source === 'customer_arr_history') {
      const ac = react.after_cancelling || {}, ap = react.after_pause || {};
      return `Customer ARR history ${hist.from}–${hist.to}: ${react.count || 0} returns (${money(react.arr || 0)}) — `
        + `${ac.count || 0} after cancelling (${money(ac.arr || 0)}) and ${ap.count || 0} after a pause (${money(ap.arr || 0)}), `
        + `${money(react.above_baseline_arr || 0)} above the ARR customers left with; `
        + `${react.back_as_new_business || 0} customers back after the restart window booked as new business; ${expansion}.`;
    }
    return `${hist.from ? `Opportunities ${hist.from}–${hist.to}` : 'No opportunities loaded'}: ${react.count || 0} returns (${money(react.arr || 0)}), ${react.with_departure || 0} with a recorded churn; ${expansion}.`;
  }

  /**
   * The policy and rates table. ``o.word`` names whose calculation the right column describes ("Plan" or "Forecast");
   * the page passes the parts only it knows: the payroll tax rate and where it comes from, and the renewal base.
   */
  function tableHtml(o) {
    const inp = o.inputs || {};
    const ans = (inp.policy && inp.policy.answers) || {};
    const ret = o.returns;
    const kind = o.word === 'Forecast' ? 'forecast' : 'planned';
    const shown = v => (v == null ? '<span style="color:var(--text3)">unanswered</span>' : String(v).replace(/_/g, ' '));
    const row = (label, answer, does) => `<tr><td>${label}</td><td>${answer}</td><td>${does}</td></tr>`;
    let returnRows = '';
    if (ret) {
      const ra = (inp.returns && inp.returns.answers) || {};
      const hist = (inp.returns && inp.returns.history) || {};
      const basis = ret.basis && RETURN_BASIS_LABEL[ret.basis] ? RETURN_BASIS_LABEL[ret.basis] + '; ' : '';
      const rate = ret.reactRate ? String(ret.reactRate).replace(/_/g, ' ') + ' rate' : '—';
      const react = ret.reactShare == null ? `not in the ${o.word.toLowerCase()} — ${ret.reactReason}`
        : ret.reactShare === 0 ? 'none' : `${pct(ret.reactShare)} of reactivation ARR at the ${rate}`;
      const exp = ret.expShare == null ? `not in the ${o.word.toLowerCase()} — ${ret.expReason}` : `${pct(ret.expShare)} of expansion ARR`;
      returnRows = row('7.21 / 7.22 Back after cancelling / after a pause', `${shown(ra['7.21'])} / ${shown(ra['7.22'])}`, `${o.word}: ${basis}${react}`)
        + row('7.23 Rate on customers back after cancelling or a pause', shown(ra['7.23']), `${o.word}: ${rate}`)
        + row('7.24 Expansion after a contraction', shown(ra['7.24']), `${o.word}: ${exp}`)
        + `<tr><td>History behind the shares</td><td colspan="2">${historyBehindShares(hist, hist.reactivation || {}, hist.expansion || {}, o.money)}</td></tr>`;
    }
    const day = (inp.plan_schedule || []).map(r => r.loaded_at || '').sort().pop() || '';
    const opening = inp.opening || {};
    const plan = inp.plan_schedule;
    const treat = kind => termText(plan, kind, o.periods, t => (t.capitalize ? `capitalized, ${t.months} months straight-line from the month incurred` : 'expensed when earned'));
    const planKinds = KINDS.map(([kind]) => kind).filter(kind => (plan || []).some(r => r.opportunity_type === kind));
    const perKind = word => {
      const said = planKinds.map(kind => [kindName(kind), termText(plan, kind, o.periods, word)]);
      return !said.length ? 'no comp plan' : said.every(x => x[1] === said[0][1]) ? said[0][1] : said.map(x => x.join(' ')).join('; ');
    };
    const timing = perKind(t => 'paid ' + monthsAfter(t.lag));
    const tax = perKind(t => (t.taxCapitalized ? 'capitalized with the commission' : 'expensed when paid, in Sales payroll taxes'));
    const conflicts = answerConflicts(inp, o.periods[0]);
    const extra = k => (ret && ret.reactRate === k ? ' + commissionable reactivation ARR' : '');
    return `<table class="${o.cls}" id="comm-policy"><tbody>
    <tr class="sec"><td colspan="3">Policy (read-only). The comp plan runs the calculation; the onboarding answers are checked against it</td></tr>
    ${row('7.14 New &amp; expansion commissions', shown(ans['7.14']), `${o.word}: new business ${treat('new_business')}; expansion ${treat('expansion')}`)}
    ${row('7.15 / 7.16 Amortization months', `${shown(ans['7.15'])} / ${shown(ans['7.16'])}`, `Opening balance runs off as past deals amortize (${(opening.amortization_months || []).join(', ') || '—'} months; first cohort ${opening.first_cohort || '—'})`)}
    ${row('7.17 Renewal commissions', shown(ans['7.17']), `${o.word}: ${treat('renewal')}`)}
    ${row('7.18 When paid', shown(ans['7.18']), `${o.word}: ${timing}`)}
    ${row('7.19 Payroll tax on commissions', shown(ans['7.19']), `${o.word}: ${tax}, at ${pct(o.taxRate)} of commissions paid (${o.taxSource})`)}
    ${row('7.20 Payout system of record', shown(ans['7.20']), '')}
    ${conflicts.length ? `<tr><td style="color:var(--amber)">⚠ Onboarding and the comp plan disagree</td><td colspan="2">${conflicts.join('. ')}. The comp plan is used.</td></tr>` : ''}
    ${returnRows}
    <tr class="sec"><td colspan="3">Rates (the loaded comp plan${day ? ', imported ' + String(day).slice(0, 10) : ''}; the Budget and Forecast engines use the same plan)</td></tr>
    ${row('New business (Sales)', rateText(inp.plan_schedule, 'new_business', o.periods), `× ${kind} new business ARR${extra('new_business')}`)}
    ${row('Expansion (Sales)', rateText(inp.plan_schedule, 'expansion', o.periods), `× ${kind} expansion ARR${ret && ret.expShare != null && ret.expShare < 1 ? ' × ' + pct(ret.expShare) + ' above prior level' : ''}${extra('expansion')}`)}
    ${row('Renewal (Customer Success)', rateText(inp.plan_schedule, 'renewal', o.periods), `× ${o.renewalBase}`)}
  </tbody></table>`;
  }

  /**
   * The rows of the deferred commissions table, the same in both engines, Sales and Customer Success apart.
   * Each page fills the keys for its months. ``bal`` is a balance ("first" shows the year's first month).
   */
  function rollRows(ret) {
    return [
      { type: 'sec', label: 'Commissions earned (bookings × rate)' },
      { key: 'earnedNb', label: 'New business', indent: true },
      { key: 'earnedExp', label: 'Expansion', indent: true },
      { key: 'earnedReact', label: `of which reactivation (in ${ret && ret.reactRate === 'expansion' ? 'expansion' : 'new business'})`, indent: true },
      { key: 'earnedSales', label: 'Sales', sub: true },
      { key: 'earnedCs', label: 'Customer Success: renewals', sub: true },
      { key: 'earnedTot', label: 'Total earned', sub: true },
      { type: 'sec', label: 'Cash payouts' },
      { key: 'paidSales', label: 'Sales commissions paid', indent: true },
      { key: 'paidCs', label: 'Customer Success commissions paid', indent: true },
      { key: 'payouts', label: 'Total payouts (cash)', sub: true },
      { type: 'sec', label: 'Deferred commissions roll-forward' },
      { key: 'dcBeg', label: 'Beginning balance', indent: true, bal: 'first' },
      { key: 'capitalized', label: '+ Capitalized', indent: true },
      { key: 'amortPast', label: '− Amortization of past deals', indent: true },
      { key: 'amortNew', label: '− Amortization of new deals', indent: true },
      { key: 'dcEnd', label: 'Ending balance', sub: true, bal: 'last' },
      { key: 'dcCurrent', label: 'Current portion (next 12 months of amortization)', indent: true, bal: 'last' },
      { key: 'dcNoncurrent', label: 'Noncurrent portion', indent: true, bal: 'last' },
      { type: 'sec', label: 'P&L expense' },
      { key: 'amort', label: 'Amortization', indent: true },
      { key: 'expensedNew', label: 'New & expansion expensed', indent: true },
      { key: 'expSales', label: 'Sales', sub: true },
      { key: 'expCs', label: 'Customer Success: renewals', sub: true },
      { key: 'expense', label: 'Total commission expense', sub: true },
      { type: 'sec', label: 'Accrued commissions (earned, not yet paid)' },
      { key: 'accruedEnd', label: 'Ending balance', indent: true, bal: 'last' },
      { type: 'sec', label: 'In Sales payroll taxes, not commission expense' },
      { key: 'tax', label: 'Employer payroll tax on commissions paid', indent: true },
    ];
  }

  function checksHtml(cls, checks) {
    return `<table class="${cls}"><tbody><tr class="sec"><td colspan="3">Checks</td></tr>` + checks.map(c => {
      const mark = c.ok ? '<span style="color:var(--teal)">✓ pass</span>' : c.review ? '<span style="color:var(--amber)">review</span>' : '<span style="color:var(--amber)">⚠ fail</span>';
      return `<tr><td>${c.label}</td><td>${mark}</td><td>${c.detail || ''}</td></tr>`;
    }).join('') + '</tbody></table>';
  }

  global.SMPLCommissionPolicy = { returnsPolicy, planAt, terms, roll, rowValues, answerConflicts, tableHtml, rollRows, checksHtml };
})(window);
