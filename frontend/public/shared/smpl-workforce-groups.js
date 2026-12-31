/**
 * Workforce plan groups and the budget's beginning headcount, levels and pay.
 *
 * GROUPS rolls loaded departments up the way the income statement does: Sales, Customer Success and Marketing
 * (S&M), Engineering and Product (R&D), G&A, Finance and Support (G&A). The Forecast Engine's FC_HC_DEPTS uses
 * the same departments (checked by scripts/verify-workforce-groups.mjs).
 */
(function (root) {
  'use strict';

  var GROUPS = [
    { key: 'sales', depts: ['Sales'] },
    { key: 'cs', depts: ['Customer Success'] },
    { key: 'marketing', depts: ['Marketing'] },
    { key: 'rd', depts: ['R&D', 'Product', 'Engineering'] },
    { key: 'ga', depts: ['G&A', 'Finance', 'Support'] },
  ];
  var NO_LEVEL = 'No level';

  function groupOf(dept) {
    var d = String(dept || '').trim();
    for (var i = 0; i < GROUPS.length; i++) {
      if (GROUPS[i].depts.indexOf(d) >= 0) return GROUPS[i].key;
    }
    return null;
  }

  function emptyByGroup(make) {
    var out = {};
    GROUPS.forEach(function (g) { out[g.key] = make(); });
    return out;
  }

  /**
   * Per group, the sum of byDept[dept][idx] over the group's departments that have a value there; null when none
   * does. Departments no group covers are listed, not counted.
   */
  function groupValues(byDept, idx) {
    var values = emptyByGroup(function () { return null; });
    var unmapped = [];
    Object.keys(byDept || {}).forEach(function (dept) {
      var key = groupOf(dept);
      if (!key) { unmapped.push(dept); return; }
      var series = byDept[dept];
      var v = series && series[idx];
      if (v == null) return;
      values[key] = (values[key] || 0) + Number(v);
    });
    return { values: values, unmapped: unmapped };
  }

  /** L2 < L3 < ... < L10; levels without a number sort by name, "No level" last. */
  function levelOrder(a, b) {
    if (a === NO_LEVEL || b === NO_LEVEL) return a === b ? 0 : (a === NO_LEVEL ? 1 : -1);
    var ma = /^(\D*)(\d+)/.exec(a);
    var mb = /^(\D*)(\d+)/.exec(b);
    if (ma && mb && ma[1] === mb[1]) return Number(ma[2]) - Number(mb[2]);
    return a < b ? -1 : (a > b ? 1 : 0);
  }

  /**
   * Beginning heads, base salary and bonus % by group x level from the employees on the roster at the prior
   * year's last month. Salary is the level's total base over its heads: an employee with no base salary adds a
   * head and no pay, and is counted in missingBase. Bonus % is the level's bonus (variable pay less commission
   * target) over its base. Hire dates are kept by group for service-based terms; missing ones are counted.
   */
  function startTable(rows) {
    var out = {
      levels: emptyByGroup(function () { return []; }),
      heads: emptyByGroup(function () { return {}; }),
      comp: emptyByGroup(function () { return {}; }),
      hires: emptyByGroup(function () { return []; }),
      total: 0,
      unmapped: [],
      missingLevel: 0,
      missingBase: 0,
      missingHire: 0,
    };
    var sums = emptyByGroup(function () { return {}; });
    (rows || []).forEach(function (r) {
      var key = groupOf(r.dept);
      if (!key) {
        if (out.unmapped.indexOf(r.dept) < 0) out.unmapped.push(r.dept);
        return;
      }
      var lvl = String(r.lvl || '').trim();
      if (!lvl) { lvl = NO_LEVEL; out.missingLevel += 1; }
      if (r.base == null) out.missingBase += 1;
      if (/^\d{4}-\d{2}-\d{2}$/.test(String(r.hire || ''))) out.hires[key].push(String(r.hire));
      else out.missingHire += 1;
      var s = sums[key][lvl] || (sums[key][lvl] = { n: 0, base: 0, bonus: 0 });
      s.n += 1;
      s.base += Number(r.base || 0);
      s.bonus += Number(r.bonus || 0);
      out.total += 1;
    });
    GROUPS.forEach(function (g) {
      var levels = Object.keys(sums[g.key]).sort(levelOrder);
      out.levels[g.key] = levels;
      levels.forEach(function (lvl) {
        var s = sums[g.key][lvl];
        out.heads[g.key][lvl] = s.n;
        out.comp[g.key][lvl] = { salary: s.base / s.n, bonusPct: s.base > 0 ? (100 * s.bonus) / s.base : 0 };
      });
    });
    return out;
  }

  /**
   * Departments for `heads` new hires in a plan group that covers several (R&D / Product, G&A / Support). Each
   * hire goes to the department furthest below its share of `start`, so the group keeps its department mix.
   * `now` is heads by department before these hires.
   */
  function placeHires(start, now, heads) {
    var teams = Object.keys(start).sort();
    var held = {};
    teams.forEach(function (team) { held[team] = now[team] || 0; });
    var startTotal = teams.reduce(function (s, team) { return s + (start[team] || 0); }, 0);
    var out = {};
    for (var i = 0; i < heads; i++) {
      var total = teams.reduce(function (s, team) { return s + held[team]; }, 0) + 1;
      var best = teams[0];
      var bestGap = -Infinity;
      teams.forEach(function (team) {
        var gap = (startTotal ? (start[team] || 0) / startTotal : 1 / teams.length) * total - held[team];
        if (gap > bestGap + 1e-9) { best = team; bestGap = gap; }
      });
      held[best] += 1;
      out[best] = (out[best] || 0) + 1;
    }
    return out;
  }

  /**
   * Planned pay and stock comp by month and department, from a version's own account rows. Support and
   * Customer Success pay is split between cost of revenue and operating expense, and both count.
   */
  function payByDepartment(detail) {
    var pay = {};
    (detail || []).forEach(function (r) {
      if (r.line_type === 'bs') return;
      var kind = r.expense_type === 'Stock-Based Compensation' ? 'sbc'
        : (/^(Salaries and Wages|Bonus|Severance|Payroll Taxes|Benefits|Retirement Match|Labor)$/.test(r.expense_type) ? 'cash' : null);
      if (!kind) return;
      var key = r.period + '|' + r.department;
      var slot = pay[key] || (pay[key] = { cash: 0, sbc: 0 });
      slot[kind] += Number(r.amount != null ? r.amount : r.forecast_amount) || 0;
    });
    return pay;
  }

  function cents(v) { return Math.round(v * 100) / 100; }

  /**
   * One headcount row, the same columns for a budget and a forecast. `quota` is the annual quota of the people on
   * staff at month end, and the ramped share of it.
   */
  function headcountRow(stamp, department, h, cost, quota, openReqs) {
    return Object.assign({}, stamp, {
      department: department,
      headcount_beginning: h.bop, new_hires: h.hires, attrition: h.exits, headcount_ending: h.ending,
      open_requisitions: openReqs || 0,
      monthly_cash_payroll_cost: cost ? cents(cost.cash) : '',
      monthly_gaap_payroll_cost: cost ? cents(cost.cash + cost.sbc) : '',
      monthly_sbc: cost ? cents(cost.sbc) : '',
      quota_capacity_arr: quota ? cents(quota.annual) : 0,
      ramped_quota_capacity_arr: quota ? cents(quota.ramped) : 0,
      plan_source: 'engine',
    });
  }

  /**
   * One person, the same columns for a budget and a forecast. `x.emp` is someone already on staff; without it the
   * person is a planned hire. Benefits load is payroll tax, 401(k) and the year's health premium over their pay.
   * Stock comp is planned by department from the GL, so a person has none of their own.
   */
  function employeeRow(stamp, x, o) {
    var e = x.emp;
    var health = (o.rates.health || []).reduce(function (s, v) { return s + (v || 0); }, 0);
    var commission = o.commission || 0;
    var pay = (x.salary || 0) + (x.bonusAnnual || 0);
    var load = pay > 0 ? (o.rates.taxRate || 0) + (o.rates.k401Rate || 0) + health / pay : 0;
    var quota = o.quota || 0;
    var known = x.salary != null;
    var end = x.end ? x.end + '-' + String(new Date(Number(x.end.slice(0, 4)), Number(x.end.slice(5, 7)), 0).getDate()).padStart(2, '0') : '';
    return Object.assign({}, stamp, {
      employee_id: x.empId, employee_name: e ? e.name || '' : '', department: x.team, sub_department: e ? e.sub || '' : '',
      role: x.role, level: x.level, region: x.region, employment_status: e ? 'Active' : 'Planned',
      hire_date: e ? e.hire || '' : x.start, termination_date: end, termination_type: x.endKind || '',
      base_salary: known ? cents(x.salary) : '', variable_comp: cents((x.bonusAnnual || 0) + commission), commission_target: cents(commission),
      merit_increase_pct: x.merit && o.raise ? o.rates.meritRate : '', merit_effective_date: x.merit ? o.raise || '' : '',
      benefits_load_pct: Math.round(load * 1e6) / 1e6,
      fully_loaded_cash_cost: known ? cents((pay + commission) * (1 + load)) : '',
      quota_carrying: quota > 0 ? 'Yes' : 'No', annual_quota_arr: cents(quota),
      productivity_ramp_months: x.ramp != null ? x.ramp : (e && e.ramp != null ? e.ramp : ''),
      source: o.source,
    });
  }

  var api = {
    employeeRow: employeeRow,
    GROUPS: GROUPS,
    NO_LEVEL: NO_LEVEL,
    groupOf: groupOf,
    groupValues: groupValues,
    levelOrder: levelOrder,
    startTable: startTable,
    placeHires: placeHires,
    payByDepartment: payByDepartment,
    headcountRow: headcountRow,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.SMPLWorkforceGroups = api;
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
