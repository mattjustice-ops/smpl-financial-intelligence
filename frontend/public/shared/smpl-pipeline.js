/**
 * Shared ARR forecast engine — opportunity pipeline + renewal cohorts.
 * Used by Forecast Engine (with levers) and Board Platform (default levers).
 */
(function (g) {
  "use strict";

  var DEFAULT_LEVERS = {
    nb: 1,
    exp: 1,
    churn: 1,
    ren_adj: 0,
  };

  function getSrc() {
    if (g.SRC && g.SRC.opp_pipeline) {
      return {
        actuals: g.SRC.actuals || {},
        opp_pipeline: g.SRC.opp_pipeline || {},
        renewals: g.SRC.renewals || {},
      };
    }
    return null;
  }

  function arrFromActuals(period, src) {
    var a = src.actuals[period];
    if (!a) return null;
    return {
      arr_bop: a.arr_bop,
      arr_nb: a.arr_nb,
      arr_exp: a.arr_exp,
      arr_react: a.arr_react,
      arr_cont: a.arr_cont,
      arr_nr_churn: a.arr_churn,
      ren_churn: null,
      arr_eop: a.arr_eop,
      grr: a.grr != null ? a.grr : null,
      nrr: a.nrr != null ? a.nrr : null,
      is_actual: true,
    };
  }

  /** Loaded forecast ARR movements for a month (warehouse forecast MRR waterfall), when present. */
  function loadedForecastArr(period, src) {
    var base = (src && src.baseline) || g.SMPL_BASELINE_ENGINE;
    var row = base && base[period] && base[period].arr;
    return row && row.arr_eop != null && row.arr_nb != null ? row : null;
  }

  /**
   * One contract event's total for a month. The goal holds: a new opportunity takes up part of it, and the
   * total rises only when the weighted opportunities pass it. ``levers.goals`` holds typed goals by month
   * and event; without it (the loaded forecast itself) the loaded amount stands.
   */
  function eventTotal(period, key, type, loaded, src, levers) {
    if (!levers.goals) return loaded;
    var typed = levers.goals[period] && levers.goals[period][key];
    var goal = typed != null ? Number(typed) : loaded;
    var bucket = src.opp_pipeline && src.opp_pipeline[period] && src.opp_pipeline[period][type];
    var weighted = bucket ? Number(bucket.weighted) || 0 : 0;
    return weighted - goal >= 1 ? weighted : goal;
  }

  /**
   * Loaded forecast month with levers applied as changes to its movements. At default levers this
   * is the loaded month. Renewal-rate changes need a loaded renewal pipeline (``src.renewals``).
   */
  function leveredLoadedMonth(period, bopArr, base, src, levers) {
    var ren = src.renewals && src.renewals[period];
    var renShift = ren && ren.arr ? ren.arr * (levers.ren_adj || 0) : 0;
    var total = function (key, type, loaded) { return eventTotal(period, key, type, loaded, src, levers); };
    var nb = total("nb", "New Business", Number(base.arr_nb)) * (levers.nb != null ? levers.nb : 1);
    var exp = total("exp", "Expansion", Number(base.arr_exp || 0)) * (levers.exp != null ? levers.exp : 1);
    var react = total("react", "Reactivation", Number(base.arr_react || 0));
    var cont = total("cont", "Contraction", Math.abs(Number(base.arr_cont || 0)));
    var churn = Math.max(0, total("churn", "Churn", Math.abs(Number(base.arr_churn != null ? base.arr_churn : base.arr_nr_churn || 0))) * (levers.churn != null ? levers.churn : 1) - renShift);
    var arr_nn = nb + exp + react - cont - churn;
    return {
      arr_bop: bopArr,
      gross_ren: ren && ren.arr ? ren.arr : null,
      arr_ren: null,
      ren_churn: null,
      arr_nb: nb,
      arr_exp: exp,
      arr_react: react,
      arr_cont: cont,
      arr_nr_churn: churn,
      arr_churn: churn,
      arr_nn: arr_nn,
      arr_eop: bopArr + arr_nn,
      grr: bopArr > 0 ? (bopArr - cont - churn) / bopArr : null,
      nrr: bopArr > 0 ? (bopArr + exp + react - cont - churn) / bopArr : null,
      is_actual: false,
      _src: "loaded_forecast",
    };
  }

  function computeForecastMonth(period, bopArr, src, levers) {
    levers = levers || DEFAULT_LEVERS;
    var loaded = loadedForecastArr(period, src);
    if (loaded) return leveredLoadedMonth(period, bopArr, loaded, src, levers);
    var opps = src.opp_pipeline[period] || {};
    var ren_p = (src.renewals && src.renewals[period]) || { arr: 0, weighted: 0, count: 0 };
    var gross_ren = ren_p.arr || 0;
    var ren_rate = Math.min(
      1,
      Math.max(0, ren_p.weighted / Math.max(1, gross_ren) + (levers.ren_adj || 0))
    );
    var arr_ren = gross_ren * ren_rate;
    var ren_churn = gross_ren - arr_ren;
    var total = function (key, type) {
      return eventTotal(period, key, type, (opps[type] && opps[type].weighted) || 0, src, levers);
    };
    var nb = total("nb", "New Business") * (levers.nb || 1);
    var exp = total("exp", "Expansion") * (levers.exp || 1);
    var react = total("react", "Reactivation");
    var cont = total("cont", "Contraction");
    var nr_churn = total("churn", "Churn") * (levers.churn || 1);
    var arr_nn = arr_ren - gross_ren + nb + exp + react - cont - nr_churn;
    var arr_eop = bopArr + arr_nn;
    return {
      arr_bop: bopArr,
      gross_ren: gross_ren,
      arr_ren: arr_ren,
      ren_churn: ren_churn,
      arr_nb: nb,
      arr_exp: exp,
      arr_react: react,
      arr_cont: cont,
      arr_nr_churn: nr_churn,
      arr_churn: ren_churn + nr_churn,
      arr_nn: arr_nn,
      arr_eop: arr_eop,
      grr: bopArr > 0 ? (bopArr - cont - ren_churn - nr_churn) / bopArr : null,
      nrr: bopArr > 0 ? (bopArr + arr_nn - nb) / bopArr : null,
      is_actual: false,
    };
  }

  function computeArrSeries(allPeriods, closeMonth, levers, src) {
    src = src || getSrc();
    if (!src || !allPeriods || !closeMonth) {
      return { byPeriod: {}, decEop: null };
    }
    levers = levers || DEFAULT_LEVERS;
    var byPeriod = {};
    var closeIdx = allPeriods.indexOf(closeMonth);
    if (closeIdx < 0) return { byPeriod: byPeriod, decEop: null };

    for (var i = 0; i <= closeIdx; i++) {
      var act = arrFromActuals(allPeriods[i], src);
      if (act) byPeriod[allPeriods[i]] = act;
    }

    var seedIdx = closeIdx;
    while (seedIdx >= 0) {
      var seed = src.actuals[allPeriods[seedIdx]];
      if (seed && seed.arr_eop != null) break;
      seedIdx -= 1;
    }
    if (seedIdx < 0) {
      for (var k = 0; k < allPeriods.length; k++) {
        if (byPeriod[allPeriods[k]]) continue;
        var stored = loadedForecastArr(allPeriods[k], src);
        if (stored) byPeriod[allPeriods[k]] = stored;
      }
    } else {
      var bop = src.actuals[allPeriods[seedIdx]].arr_eop;
      for (var j = seedIdx + 1; j < allPeriods.length; j++) {
        var fp = allPeriods[j];
        if (j <= closeIdx) {
          var gapAct = arrFromActuals(fp, src);
          if (gapAct && gapAct.arr_eop != null) {
            byPeriod[fp] = gapAct;
            bop = gapAct.arr_eop;
            continue;
          }
        }
        var fc = computeForecastMonth(fp, bop, src, levers);
        byPeriod[fp] = fc;
        bop = fc.arr_eop;
      }
    }

    var dec = allPeriods[allPeriods.length - 1];
    return {
      byPeriod: byPeriod,
      decEop: byPeriod[dec] ? byPeriod[dec].arr_eop : null,
    };
  }

  function getArr(period, allPeriods, closeMonth, levers, src) {
    var series = computeArrSeries(allPeriods, closeMonth, levers, src);
    return series.byPeriod[period] || null;
  }

  g.SMPLPipeline = {
    DEFAULT_LEVERS: DEFAULT_LEVERS,
    getSrc: getSrc,
    arrFromActuals: arrFromActuals,
    computeForecastMonth: computeForecastMonth,
    loadedForecastArr: loadedForecastArr,
    computeArrSeries: computeArrSeries,
    getArr: getArr,
  };
})(typeof window !== "undefined" ? window : globalThis);
