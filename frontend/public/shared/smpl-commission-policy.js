/**
 * Commission definitions, in one place for the Budget and Forecast engines: which ARR earns commission (onboarding
 * 7.21–7.24), the comp plan in force each month, and the policy table, roll-forward rows and checks both pages show.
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
   * the page passes the parts only it knows: treatment, timing, payroll tax, opening and renewal base.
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
    const extra = k => (ret && ret.reactRate === k ? ' + commissionable reactivation ARR' : '');
    return `<table class="${o.cls}" id="comm-policy"><tbody>
    <tr class="sec"><td colspan="3">Policy (read-only — change it in onboarding, not here)</td></tr>
    ${row('7.14 New &amp; expansion commissions', shown(ans['7.14']), `${o.word}: new business ${o.treatNew}; expansion ${o.treatExp}`)}
    ${row('7.15 / 7.16 Amortization months', `${shown(ans['7.15'])} / ${shown(ans['7.16'])}`, `Opening balance runs off as past deals amortize (${(opening.amortization_months || []).join(', ') || '—'} months; first cohort ${opening.first_cohort || '—'})`)}
    ${row('7.17 Renewal commissions', shown(ans['7.17']), `${o.word}: ${o.renewal}`)}
    ${row('7.18 When paid', shown(ans['7.18']), `${o.word}: paid ${o.timing}`)}
    ${row('7.19 Payroll tax on commissions', shown(ans['7.19']), `${o.word}: ${o.tax}`)}
    ${row('7.20 Payout system of record', shown(ans['7.20']), '')}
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
      { type: 'sec', label: 'Deferred commissions roll-forward (Sales)' },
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
      { key: 'expCs', label: 'Customer Success: renewals expensed', sub: true },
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

  global.SMPLCommissionPolicy = { returnsPolicy, planAt, tableHtml, rollRows, checksHtml };
})(window);
