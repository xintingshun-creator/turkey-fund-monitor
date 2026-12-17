/* ===========================================================================
   Turkey Fund Monitor — Banyan festival decorations
   ---------------------------------------------------------------------------
   A small, self-contained layer that hangs restrained, hand-drawn ornaments
   on the existing banyan for Chinese holidays. It NEVER changes the tree,
   background or interaction: decorations live in one extra <g> with
   pointer-events:none, so leaf clicks / fall / tear / entry are untouched.

   • Time source is ALWAYS Asia/Shanghai (UTC+8), never the visitor's locale.
   • Solar + lunar festivals. Lunar uses the standard 1900–2100 lunarInfo
     table (a real lunisolar conversion, not last year's date copied over).
   • Each festival has a short window: preDays (quiet, fewer ornaments) →
     the day itself (full) → postDays (quiet) → removed. No festival, no decor.
   • Dev preview: ?festival=<id> forces one festival; ?festival=list shows ids.
     These flags are inert for normal visitors.
   =========================================================================== */
(function () {
  'use strict';

  var svg = document.getElementById('banyanSvg');
  var treeGroup = document.getElementById('treeGroup');
  if (!svg || !treeGroup) return;

  /* ---- China date (the single source of truth) ------------------------- */
  function chinaYMD(now) {
    try {
      var f = new Intl.DateTimeFormat('en-US', {
        timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit'
      });
      var p = {}, parts = f.formatToParts(now || new Date());
      parts.forEach(function (x) { p[x.type] = x.value; });
      return { y: +p.year, m: +p.month, d: +p.day };
    } catch (e) {
      var d = now || new Date();
      return { y: d.getFullYear(), m: d.getMonth() + 1, d: d.getDate() };
    }
  }
  function utcDay(y, m, d) { return Math.floor(Date.UTC(y, m - 1, d) / 86400000); }
  function dayToYMD(n) {
    var dt = new Date(n * 86400000);
    return { y: dt.getUTCFullYear(), m: dt.getUTCMonth() + 1, d: dt.getUTCDate() };
  }

  /* ---- Lunar conversion: standard lunarInfo table, 1900–2100 ---------- */
  var LUNAR = [
    0x04bd8,0x04ae0,0x0a570,0x054d5,0x0d260,0x0d950,0x16554,0x056a0,0x09ad0,0x055d2,
    0x04ae0,0x0a5b6,0x0a4d0,0x0d250,0x1d255,0x0b540,0x0d6a0,0x0ada2,0x095b0,0x14977,
    0x04970,0x0a4b0,0x0b4b5,0x06a50,0x06d40,0x1ab54,0x02b60,0x09570,0x052f2,0x04970,
    0x06566,0x0d4a0,0x0ea50,0x06e95,0x05ad0,0x02b60,0x186e3,0x092e0,0x1c8d7,0x0c950,
    0x0d4a0,0x1d8a6,0x0b550,0x056a0,0x1a5b4,0x025d0,0x092d0,0x0d2b2,0x0a950,0x0b557,
    0x06ca0,0x0b550,0x15355,0x04da0,0x0a5d0,0x14573,0x052d0,0x0a9a8,0x0e950,0x06aa0,
    0x0aea6,0x0ab50,0x04b60,0x0aae4,0x0a570,0x05260,0x0f263,0x0d950,0x05b57,0x056a0,
    0x096d0,0x04dd5,0x04ad0,0x0a4d0,0x0d4d4,0x0d250,0x0d558,0x0b540,0x0b5a0,0x195a6,
    0x095b0,0x049b0,0x0a974,0x0a4b0,0x0b27a,0x06a50,0x06d40,0x0af46,0x0ab60,0x09570,
    0x04af5,0x04970,0x064b0,0x074a3,0x0ea50,0x06b58,0x055c0,0x0ab60,0x096d5,0x092e0,
    0x0c960,0x0d954,0x0d4a0,0x0da50,0x07552,0x056a0,0x0abb7,0x025d0,0x092d0,0x0cab5,
    0x0a950,0x0b4a0,0x0baa4,0x0ad50,0x055d9,0x04ba0,0x0a5b0,0x15176,0x052b0,0x0a930,
    0x07954,0x06aa0,0x0ad50,0x05b52,0x04b60,0x0a6e6,0x0a4e0,0x0d260,0x0ea65,0x0d530,
    0x05aa0,0x076a3,0x096d0,0x04bd7,0x04ad0,0x0a4d0,0x1d0b6,0x0d250,0x0d520,0x0dd45,
    0x0b5a0,0x056d0,0x055b2,0x049b0,0x0a577,0x0a4b0,0x0aa50,0x1b255,0x06d20,0x0ada0,
    0x14b63,0x09370,0x049f8,0x04970,0x064b0,0x168a6,0x0ea50,0x06b20,0x1a6c4,0x0aae0,
    0x0a2e0,0x0d2e3,0x0c960,0x0d557,0x0d4a0,0x0da50,0x05d55,0x056a0,0x0a6d0,0x055d4,
    0x052d0,0x0a9b8,0x0a950,0x0b4a0,0x0b6a6,0x0ad50,0x055a0,0x0aba4,0x0a5b0,0x052b0,
    0x0b273,0x06930,0x07337,0x06aa0,0x0ad50,0x14b55,0x04b60,0x0a570,0x054e4,0x0d160,
    0x0e968,0x0d520,0x0daa0,0x16aa6,0x056d0,0x04ae0,0x0a9d4,0x0a2d0,0x0d150,0x0f252,
    0x0d520
  ];
  function leapMonth(y) { return LUNAR[y - 1900] & 0xf; }
  function leapDays(y) {
    // Leap-month length lives in bit 0x10000 of the CURRENT year's entry.
    if (leapMonth(y)) return (LUNAR[y - 1900] & 0x10000) ? 30 : 29;
    return 0;
  }
  function yearDays(y) {
    var sum = 348;
    for (var i = 0x8000; i > 0x8; i >>= 1) sum += (LUNAR[y - 1900] & i) ? 1 : 0;
    return sum + leapDays(y);
  }
  function monthDays(y, m) {
    return (LUNAR[y - 1900] & (0x10000 >> m)) ? 30 : 29;
  }
  function solarToLunar(y, m, d) {
    if (y < 1900 || y > 2100) return null;
    var offset = utcDay(y, m, d) - utcDay(1900, 1, 31);
    if (offset < 0) return null;
    var i, temp = 0, leap = leapMonth(y);
    for (i = 1900; i < y && offset > 0; i++) { temp = yearDays(i); offset -= temp; }
    if (offset < 0) { offset += temp; i--; }
    var ly = i, isLeap = false;
    for (i = 1; i < 13 && offset > 0; i++) {
      if (leap > 0 && i === leap + 1 && !isLeap) { --i; isLeap = true; temp = leapDays(ly); }
      else { temp = monthDays(ly, i); }
      if (isLeap && i === leap + 1) isLeap = false;
      offset -= temp;
    }
    if (offset === 0 && leap > 0 && i === leap + 1) {
      if (isLeap) { isLeap = false; } else { isLeap = true; --i; }
    }
    if (offset < 0) { offset += temp; --i; }
    return { y: ly, m: i, d: offset + 1, leap: isLeap };
  }
  /* Lunar (y,m,d) -> solar day number. Used to compute this year's date of a
     lunar festival by searching within the solar year (robust across years). */
  function lunarToSolarDay(ly, lm, ld, preferYear) {
    for (var y = Math.max(1900, preferYear - 1); y <= Math.min(2100, preferYear + 1); y++) {
      var start = utcDay(y, 1, 1), end = utcDay(y + 1, 1, 1);
      for (var n = start; n < end; n++) {
        var s = dayToYMD(n);
        var l = solarToLunar(s.y, s.m, s.d);
        if (l && !l.leap && l.y === ly && l.m === lm && l.d === ld) return n;
      }
    }
    return null;
  }

  /* ---- Festival configuration: the single place to add holidays ------- */
  /* type: 'solar' (fixed m/d) | 'lunar' (month/day in lunar calendar)
     pre/post: quiet days around the festival (fewer, dimmer ornaments)
     priority: higher wins if two windows overlap                           */
  var FESTIVALS = [
    { id: 'newyear',    type: 'solar', m: 1,  d: 1,  pre: 1, post: 1, priority: 2, name: '元旦' },
    { id: 'valentine',  type: 'solar', m: 2,  d: 14, pre: 1, post: 0, priority: 1, name: '情人节' },
    { id: 'labour',     type: 'solar', m: 5,  d: 1,  pre: 1, post: 0, priority: 1, name: '劳动节' },
    { id: 'children',   type: 'solar', m: 6,  d: 1,  pre: 1, post: 0, priority: 1, name: '儿童节' },
    { id: 'national',   type: 'solar', m: 10, d: 1,  pre: 1, post: 1, priority: 2, name: '国庆节' },
    { id: 'christmas',  type: 'solar', m: 12, d: 25, pre: 2, post: 2, priority: 3, name: '圣诞节' },
    { id: 'spring',     type: 'lunar', m: 1,  d: 1,  pre: 2, post: 1, priority: 4, name: '春节' },
    { id: 'lantern',    type: 'lunar', m: 1,  d: 15, pre: 1, post: 1, priority: 3, name: '元宵节' },
    { id: 'dragonboat', type: 'lunar', m: 5,  d: 5,  pre: 1, post: 1, priority: 2, name: '端午节' },
    { id: 'qixi',       type: 'lunar', m: 7,  d: 7,  pre: 1, post: 1, priority: 2, name: '七夕' },
    { id: 'midautumn',  type: 'lunar', m: 8,  d: 15, pre: 2, post: 1, priority: 4, name: '中秋节' },
    { id: 'double9',    type: 'lunar', m: 9,  d: 9,  pre: 1, post: 0, priority: 1, name: '重阳节' }
  ];

  function festivalSolarDay(f, china) {
    if (f.type === 'solar') return utcDay(china.y, f.m, f.d);
    // lunar: resolve this lunar year's date; fall back to adjacent years so a
    // festival spanning New Year still resolves correctly.
    var day = lunarToSolarDay(china.y, f.m, f.d, china.y);
    if (day === null) return null;
    var s = dayToYMD(day);
    // If the resolved solar year is far from "china", also test prev/next.
    return day;
  }

  function currentFestival(china) {
    var today = utcDay(china.y, china.m, china.d);
    var best = null;
    FESTIVALS.forEach(function (f) {
      var day = festivalSolarDay(f, china);
      if (day === null) return;
      var diff = today - day;              // <0 before, 0 same day, >0 after
      var phase = null;
      if (diff === 0) phase = 'day';
      else if (diff < 0 && -diff <= f.pre) phase = 'pre';
      else if (diff > 0 && diff <= f.post) phase = 'post';
      if (!phase) return;
      if (!best || f.priority > best.f.priority ||
          (f.priority === best.f.priority && Math.abs(diff) < Math.abs(best.diff))) {
        best = { f: f, phase: phase, diff: diff };
      }
    });
    return best;
  }

  /* ---- Ornaments: hand-drawn SVG, warm botanical palette, understated ---
     Coordinates are in treeGroup space (viewBox add +55 on Y for screen).
     Anchors sit on outer branch tips, away from the dense leaf canopy.     */
  var A = {
    top:   [452, 170],
    left:  [206, 283],
    right: [688, 281],
    midL:  [340, 300],
    midR:  [562, 304]
  };
  var C = {
    gold: '#B9A77E', goldDeep: '#A98F57', red: '#97523F', redDeep: '#8C4A3F',
    green: '#66765C', ink: '#776F62', moon: '#E8DFC9', paper: '#F6F1E6'
  };

  function hang(x, y, inner, cls) {
    return '<g class="fest-dec ' + (cls || '') + '" transform="translate(' + x + ' ' + y + ')">' +
      '<path d="M0 0 C 1 6 -1 12 0 17" fill="none" stroke="' + C.ink +
      '" stroke-width="0.8" opacity="0.65"/>' + inner + '</g>';
  }
  function lantern(cx, cy, scale) {
    scale = scale || 1;
    return '<g transform="translate(' + cx + ' ' + cy + ') scale(' + scale + ')">' +
      '<ellipse cx="0" cy="13" rx="9" ry="11" fill="' + C.red + '" stroke="' + C.redDeep + '" stroke-width="0.7"/>' +
      '<path d="M-9 13 Q0 17 9 13 M-6 4 Q0 7 6 4 M-6 22 Q0 25 6 22" fill="none" stroke="' + C.gold + '" stroke-width="0.6" opacity="0.85"/>' +
      '<rect x="-4" y="1" width="8" height="2.4" rx="0.6" fill="' + C.goldDeep + '"/>' +
      '<rect x="-4" y="22.5" width="8" height="2.4" rx="0.6" fill="' + C.goldDeep + '"/>' +
      '<path d="M0 25 v6" stroke="' + C.gold + '" stroke-width="0.7"/>' +
      '</g>';
  }
  function berry(cx, cy, col) {
    return '<g transform="translate(' + cx + ' ' + cy + ')">' +
      '<circle r="3.4" fill="' + col + '" stroke="' + C.ink + '" stroke-width="0.4" opacity="0.95"/>' +
      '<circle cx="-1" cy="-1" r="0.9" fill="' + C.paper + '" opacity="0.7"/></g>';
  }
  function star(cx, cy, r) {
    var pts = [];
    for (var i = 0; i < 10; i++) {
      var a = -Math.PI / 2 + i * Math.PI / 5;
      var rr = (i % 2 === 0) ? r : r * 0.42;
      pts.push((Math.cos(a) * rr).toFixed(1) + ',' + (Math.sin(a) * rr).toFixed(1));
    }
    return '<polygon points="' + pts.join(' ') + '" fill="' + C.gold + '" transform="translate(' + cx + ' ' + cy + ')"/>';
  }

  /* Each decorator returns an SVG fragment. `full` = festival day; otherwise
     the quiet pre/post phase renders a reduced, dimmer subset. */
  var DECOR = {
    christmas: function (full) {
      var s = '';
      // little sleeping cap on the crown top
      s += '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] - 6) + ')">' +
        '<path d="M-13 2 Q0 -18 13 2 Q0 8 -13 2 Z" fill="' + C.red + '" stroke="' + C.redDeep + '" stroke-width="0.7"/>' +
        '<path d="M-13 2 Q0 8 13 2" fill="none" stroke="' + C.paper + '" stroke-width="2.4" opacity="0.85"/>' +
        '<circle cx="12" cy="-15" r="3.2" fill="' + C.moon + '" stroke="' + C.goldDeep + '" stroke-width="0.5"/></g>';
      s += hang(A.left[0], A.left[1], berry(0, 22, C.red) + berry(7, 26, C.goldDeep), 'ornament');
      if (full) {
        s += hang(A.right[0], A.right[1], berry(0, 22, C.goldDeep) + berry(6, 25, C.red), 'ornament');
        s += hang(A.midR[0], A.midR[1], berry(0, 22, C.red), 'ornament');
      }
      return s;
    },
    spring: function (full) {
      var s = hang(A.left[0], A.left[1], lantern(0, 17, 1), 'sway');
      if (full) {
        s += hang(A.right[0], A.right[1], lantern(0, 17, 0.9), 'sway2');
        // small diamond knot at the crown
        s += '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 4) + ')">' +
          '<path d="M0 -7 L7 0 L0 7 L-7 0 Z" fill="' + C.red + '" stroke="' + C.gold + '" stroke-width="0.7"/>' +
          '<path d="M-5 0 H5 M0 -5 V5" stroke="' + C.gold + '" stroke-width="0.5" opacity="0.8"/></g>';
      }
      return s;
    },
    lantern: function (full) {
      var s = hang(A.left[0], A.left[1], lantern(0, 17, 0.95), 'sway');
      s += hang(A.right[0], A.right[1], lantern(0, 17, 0.8), 'sway2');
      if (full) s += hang(A.midL[0], A.midL[1], lantern(0, 17, 0.7), 'sway');
      return s;
    },
    midautumn: function (full) {
      // a soft moon tucked at the crown edge + one small moon-cake
      var s = '<g class="fest-dec" transform="translate(' + (A.right[0] - 4) + ' ' + (A.right[1] - 30) + ')">' +
        '<circle r="13" fill="' + C.moon + '" stroke="' + C.gold + '" stroke-width="0.8" opacity="0.9"/>' +
        '<circle cx="4" cy="-3" r="10" fill="' + C.paper + '" opacity="0.55"/></g>';
      s += hang(A.left[0], A.left[1],
        '<circle cy="22" r="7.5" fill="' + C.gold + '" stroke="' + C.goldDeep + '" stroke-width="0.6"/>' +
        '<path d="M-4 22 H4 M0 18 V26" stroke="' + C.paper + '" stroke-width="0.6" opacity="0.8"/>', 'ornament');
      if (full) {
        s += '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 2) + ')">' + star(0, 0, 3) + star(18, 8, 2) + '</g>';
      }
      return s;
    },
    dragonboat: function (full) {
      // a small zongzi (triangle, tied) + two gentle mugwort leaves
      var s = hang(A.left[0], A.left[1],
        '<path d="M-7 28 L0 17 L7 28 Z" fill="' + C.green + '" stroke="' + C.ink + '" stroke-width="0.6"/>' +
        '<path d="M-7 28 L7 28 M0 17 V28" stroke="' + C.gold + '" stroke-width="0.6"/>', 'ornament');
      s += '<g class="fest-dec" transform="translate(' + A.right[0] + ' ' + A.right[1] + ')">' +
        '<path d="M0 12 Q-9 2 -14 -8 Q-2 -6 0 12 Z" fill="' + C.green + '" stroke="' + C.ink + '" stroke-width="0.5" opacity="0.85"/>' +
        '<path d="M0 12 Q9 2 14 -8 Q2 -6 0 12 Z" fill="' + C.green + '" stroke="' + C.ink + '" stroke-width="0.5" opacity="0.85"/></g>';
      if (full) s += hang(A.midL[0], A.midL[1],
        '<path d="M-6 28 L0 18 L6 28 Z" fill="' + C.green + '" stroke="' + C.ink + '" stroke-width="0.6"/>', 'ornament');
      return s;
    },
    qixi: function (full) {
      var s = '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 2) + ')">' +
        star(0, 0, 4) + star(26, 10, 2.6) + star(-24, 14, 2.2) + '</g>';
      if (full) {
        s += '<g class="fest-dec" transform="translate(' + A.right[0] + ' ' + A.right[1] + ')">' +
          star(0, 6, 3) + star(20, 20, 2.2) + '</g>';
        s += '<path class="fest-dec" d="M' + (A.top[0] - 40) + ' ' + (A.top[1] - 26) +
          ' Q' + A.top[0] + ' ' + (A.top[1] - 44) + ' ' + (A.top[0] + 48) + ' ' + (A.top[1] - 20) +
          '" fill="none" stroke="' + C.gold + '" stroke-width="0.6" opacity="0.35"/>';
      }
      return s;
    },
    double9: function (full) {
      function chrys(cx, cy) {
        var p = '';
        for (var i = 0; i < 8; i++) {
          var a = i * Math.PI / 4;
          p += '<ellipse cx="' + (Math.cos(a) * 4).toFixed(1) + '" cy="' + (Math.sin(a) * 4).toFixed(1) +
            '" rx="2.6" ry="1.3" transform="rotate(' + (a * 180 / Math.PI).toFixed(0) + ' ' +
            (Math.cos(a) * 4).toFixed(1) + ' ' + (Math.sin(a) * 4).toFixed(1) + ')" fill="' + C.gold + '" opacity="0.9"/>';
        }
        return '<g transform="translate(' + cx + ' ' + cy + ')">' + p + '<circle r="1.8" fill="' + C.goldDeep + '"/></g>';
      }
      var s = '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 2) + ')">' + chrys(0, 0) + '</g>';
      if (full) s += '<g class="fest-dec" transform="translate(' + A.left[0] + ' ' + A.left[1] + ')">' + chrys(4, 22) + '</g>';
      return s;
    },
    newyear: function (full) {
      // a small paper crane / folded bird at the crown
      var s = '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] - 2) + ')">' +
        '<path d="M-16 8 L0 -8 L16 8 L4 4 L0 14 L-4 4 Z" fill="' + C.moon + '" stroke="' + C.goldDeep + '" stroke-width="0.6"/>' +
        '<path d="M0 -8 L0 14" stroke="' + C.goldDeep + '" stroke-width="0.5"/></g>';
      if (full) {
        s += hang(A.left[0], A.left[1], star(0, 22, 3), 'ornament');
        s += hang(A.right[0], A.right[1], star(0, 22, 2.6), 'ornament');
      }
      return s;
    },
    national: function (full) {
      var s = '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 2) + ')">' + star(0, 0, 4) + '</g>';
      if (full) s += '<g class="fest-dec" transform="translate(' + A.right[0] + ' ' + A.right[1] + ')">' + star(0, 8, 2.6) + star(16, 18, 2) + '</g>';
      return s;
    },
    valentine: function (full) {
      function heart(cx, cy, sc) {
        return '<path transform="translate(' + cx + ' ' + cy + ') scale(' + sc + ')" d="M0 6 C-9 -2 -6 -10 0 -5 C6 -10 9 -2 0 6 Z" fill="' + C.gold + '" stroke="' + C.goldDeep + '" stroke-width="0.5" opacity="0.9"/>';
      }
      var s = '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 2) + ')">' + heart(0, 0, 1) + '</g>';
      if (full) s += '<g class="fest-dec" transform="translate(' + A.left[0] + ' ' + A.left[1] + ')">' + heart(4, 22, 0.8) + '</g>';
      return s;
    },
    labour: function (full) {
      function flower(cx, cy) {
        var p = '';
        for (var i = 0; i < 6; i++) {
          var a = i * Math.PI / 3;
          p += '<circle cx="' + (Math.cos(a) * 4).toFixed(1) + '" cy="' + (Math.sin(a) * 4).toFixed(1) + '" r="2.4" fill="' + C.gold + '" opacity="0.9"/>';
        }
        return '<g transform="translate(' + cx + ' ' + cy + ')">' + p + '<circle r="1.8" fill="' + C.red + '"/></g>';
      }
      return '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 2) + ')">' + flower(0, 0) + '</g>';
    },
    children: function (full) {
      var s = '<g class="fest-dec" transform="translate(' + A.top[0] + ' ' + (A.top[1] + 2) + ')">' +
        '<circle r="6" fill="' + C.moon + '" stroke="' + C.gold + '" stroke-width="0.7"/>' + star(16, 8, 2.4) + '</g>';
      if (full) s += hang(A.right[0], A.right[1], star(0, 22, 3), 'ornament');
      return s;
    }
  };

  /* ---- Apply ---------------------------------------------------------- */
  function clearDecor() {
    var old = document.getElementById('festivalDecor');
    if (old) old.parentNode.removeChild(old);
  }
  function apply(china, forceId) {
    clearDecor();
    var hit = forceId
      ? (FESTIVALS.filter(function (f) { return f.id === forceId; })[0]
          ? { f: FESTIVALS.filter(function (f) { return f.id === forceId; })[0], phase: 'day', diff: 0 }
          : null)
      : currentFestival(china);
    if (!hit || !DECOR[hit.f.id]) return null;

    var full = hit.phase === 'day';
    var g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    g.setAttribute('id', 'festivalDecor');
    g.setAttribute('pointer-events', 'none');       // never intercept clicks
    g.setAttribute('aria-hidden', 'true');
    g.setAttribute('data-festival', hit.f.id);
    g.setAttribute('data-phase', hit.phase);
    if (!full) g.setAttribute('opacity', '0.62');   // quiet pre/post phase
    g.innerHTML = DECOR[hit.f.id](full);
    treeGroup.appendChild(g);                        // last child = above canopy
    return hit;
  }

  /* Dev-only preview: ?festival=list logs ids; ?festival=<id> forces one. */
  var params = new URLSearchParams(window.location.search || '');
  var force = params.get('festival');
  var china = chinaYMD(new Date());
  var applied;
  if (force === 'list') {
    /* eslint-disable no-console */
    console.log('[festival] ids:', FESTIVALS.map(function (f) { return f.id; }).join(', '));
    applied = null;
  } else {
    applied = apply(china, force && force !== 'auto' ? force : null);
  }

  // Public, tiny API for tests / future pages. Does not affect the scene.
  window.TFMFestival = {
    chinaYMD: chinaYMD,
    solarToLunar: solarToLunar,
    festivals: FESTIVALS.map(function (f) { return f.id; }),
    current: function () { return applied; },
    preview: function (id) { applied = apply(chinaYMD(new Date()), id); return applied; },
    clear: function () { clearDecor(); applied = null; }
  };
})();
