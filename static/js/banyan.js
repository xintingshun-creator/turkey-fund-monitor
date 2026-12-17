/* Banyan — one click, one leaf that becomes the "叶" in the blessing.
   A second click tears the paper open to reveal the real fund site waiting below. */
(function () {
  'use strict';

  var svg = document.getElementById('banyanSvg');
  if (!svg) return;

  var hit = document.getElementById('treeHit');
  var message = document.getElementById('message');
  var scene = document.getElementById('paperScene');
  var tearLayer = document.getElementById('tearLayer');
  var sheetLeft = document.getElementById('sheetLeft');
  var sheetRight = document.getElementById('sheetRight');
  var siteUnder = document.getElementById('siteUnder');
  var siteFrame = document.getElementById('siteFrame');
  var skipBtn = document.getElementById('skipTear');
  var fallingLayer = document.getElementById('fallingLayer');
  var slot = document.getElementById('leafSlot');
  var leaves = Array.prototype.slice.call(svg.querySelectorAll('.leaf'));
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  var view = { x: 0, y: 0, w: 900, h: 1000 };
  function setViewBox() {
    // Narrow screens: crop only empty paper, never the crown or the roots.
    if (window.innerWidth / window.innerHeight < 0.9) {
      view = { x: 105, y: 70, w: 750, h: 900 };
    } else {
      view = { x: 0, y: 0, w: 900, h: 1000 };
    }
    svg.setAttribute('viewBox',
      view.x + ' ' + view.y + ' ' + view.w + ' ' + view.h);
  }
  setViewBox();
  window.addEventListener('resize', setViewBox);

  // Only a handful of leaves breathe; the trunk and branches never move.
  if (!reduced) {
    leaves.forEach(function (leaf, i) {
      if (i % 5 === 2) leaf.classList.add('swaying');
    });
  }

  /* ------------------------------------------------------------------
     Easter egg — a few leaves, rotated by China calendar date, hide a
     small warm blessing. Deterministic per day so a leaf that lights up
     stays clickable all day (no "randomly selected but unreachable").
     Ordinary leaves keep the exact original ceremony. This layer never
     changes the fall / tear / entry flow — it only adds a quiet surprise.
     ------------------------------------------------------------------ */
  var EGG_BLESSINGS = [
    "愿你今日所念，皆有回响",
    "一叶落，一念生，慢慢来也会抵达",
    "风记得每一片叶子的方向，也记得你的努力",
    "今天也请好好照顾自己",
    "好运，往往藏在认真生活的细节里",
    "你所等待的，正在向你走来",
    "愿你手中有光，心里有风",
    "慢一点没关系，好的事情值得等"
  ];
  var eggCodes = [];
  var eggBlessing = "";
  var eggShown = false;

  function chinaDateKey() {
    try {
      var f = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit'
      });
      var parts = f.format(new Date()).split('-');
      return parts[0] + '-' + parts[1] + '-' + parts[2];
    } catch (e) {
      return new Date().toISOString().slice(0, 10);
    }
  }
  function seedFrom(str) {
    var h = 2166136261;
    for (var i = 0; i < str.length; i++) {
      h ^= str.charCodeAt(i);
      h = (h * 16777619) >>> 0;
    }
    return h >>> 0;
  }
  // Only leaves whose own centre is actually hit first (with the same pad
  // leafAtPoint uses) qualify. This guarantees every chosen egg leaf can be
  // clicked — never a "selected but unreachable" leaf hidden under a neighbour.
  function clickableIndices() {
    var boxes = leaves.map(function (l) { return l.getBoundingClientRect(); });
    var out = [];
    for (var i = 0; i < leaves.length; i++) {
      var b = boxes[i];
      var x = b.left + b.width / 2, y = b.top + b.height / 2;
      var first = -1;
      for (var j = 0; j < leaves.length; j++) {
        var r = boxes[j];
        if (x >= r.left - 9 && x <= r.right + 9 && y >= r.top - 9 && y <= r.bottom + 9) {
          first = j; break;
        }
      }
      if (first === i) out.push(i);
    }
    return out;
  }
  function pickEggIndices(seed, pool, count) {
    pool = pool.slice();
    var state = seed || 1;
    function rnd() { state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return state / 4294967296; }
    for (var j = 0; j < count && j < pool.length; j++) {
      var k = j + Math.floor(rnd() * (pool.length - j));
      var t = pool[j]; pool[j] = pool[k]; pool[k] = t;
    }
    return pool.slice(0, count).sort(function (a, b) { return a - b; });
  }

  (function initEgg() {
    if (!leaves.length) return;
    var key = chinaDateKey();
    var seed = seedFrom('tfm-egg-' + key);
    var pool = clickableIndices();
    var count = Math.min(3, pool.length);
    var idx = pickEggIndices(seed, pool, count);
    idx.forEach(function (i) {
      var leaf = leaves[i];
      if (!leaf) return;
      leaf.classList.add('egg');
      var code = leaf.getAttribute('data-leaf');
      if (code !== null) eggCodes.push(code);
    });
    eggBlessing = EGG_BLESSINGS[seed % EGG_BLESSINGS.length];

    // Dev-only preview: ?egg=preview highlights the active leaves and prints
    // their codes. Never present for a normal visitor (no query flag).
    var preview = /[?&]egg=preview(?:[&#]|$)/.test(window.location.search || '');
    if (preview && scene) {
      eggCodes.forEach(function (code) {
        var leaf = svg.querySelector('.leaf[data-leaf="' + code + '"]');
        if (leaf) leaf.classList.add('egg-preview');
      });
      var tag = document.createElement('div');
      tag.className = 'egg-debug';
      tag.textContent = '彩蛋测试 · 叶片 ' + eggCodes.join(' / ') + ' · 祝福：' + eggBlessing;
      scene.appendChild(tag);
    }
  })();

  function showEgg(leaf) {
    if (eggShown || !scene) return;
    eggShown = true;
    if (leaf) leaf.classList.add('egg-flash');
    var el = document.getElementById('eggBlessing');
    if (!el) {
      el = document.createElement('div');
      el.id = 'eggBlessing';
      el.className = 'egg-blessing';
      el.setAttribute('aria-live', 'polite');
      scene.appendChild(el);
    }
    el.textContent = eggBlessing;
    // next frame so the transition actually runs
    requestAnimationFrame(function () { el.classList.add('show'); });
  }

  function parts(el) {
    var t = el.getAttribute('transform') || '';
    var m = /translate\(([-\d.]+)[ ,]+([-\d.]+)\)/.exec(t);
    var r = /rotate\(([-\d.]+)\)/.exec(t);
    var s = /scale\(([-\d.]+)\)/.exec(t);
    return {
      x: m ? parseFloat(m[1]) : 0,
      y: m ? parseFloat(m[2]) : 0,
      rot: r ? parseFloat(r[1]) : 0,
      scale: s ? parseFloat(s[1]) : 1
    };
  }

  function nearestLeaf(px, py) {
    var best = null;
    var bestDist = Infinity;
    for (var i = 0; i < leaves.length; i++) {
      if (leaves[i].dataset.detached) continue;
      var box = leaves[i].getBoundingClientRect();
      var dx = box.left + box.width / 2 - px;
      var dy = box.top + box.height / 2 - py;
      var dist = dx * dx + dy * dy;
      if (dist < bestDist) { bestDist = dist; best = leaves[i]; }
    }
    return best;
  }

  var locked = false;        // first click handled
  var settled = false;       // leaf has arrived, blessing complete
  var tearing = false;       // tear in progress
  var falling = false;       // leaf is on its way down
  var entered = false;       // fully inside the fund site
  var activeLeaf = null;
  var FINAL_TILT = -42.5;                 // lands with its tip up-and-right (~30° off vertical)

  // Convert the on-screen "叶" cell into the SVG coordinate space of the
  // falling layer, and size the real leaf to sit inside that cell.
  function slotTarget() {
    var ctm = fallingLayer.getScreenCTM();
    if (!ctm || !activeLeaf || !slot) return null;
    var rect = slot.getBoundingClientRect();
    var point = svg.createSVGPoint();
    point.x = rect.left + rect.width / 2;
    point.y = rect.top + rect.height / 2;
    var local = point.matrixTransform(ctm.inverse());

    var bbox = activeLeaf.getBBox();
    var screenScale = Math.abs(ctm.a) || 1;
    var fontSize = parseFloat(getComputedStyle(message).fontSize) || 22;
    // A touch above the cell centre to sit on the optical centre of the glyphs.
    local.y -= (fontSize * 0.045) / screenScale;
    var scale = (fontSize * 1.155) / (bbox.width * screenScale);

    var rad = FINAL_TILT * Math.PI / 180;
    var cx = bbox.x + bbox.width / 2;
    var cy = bbox.y + bbox.height / 2;
    var offsetX = (cx * Math.cos(rad) - cy * Math.sin(rad)) * scale;
    var offsetY = (cx * Math.sin(rad) + cy * Math.cos(rad)) * scale;

    return {
      x: local.x - offsetX,
      y: local.y - offsetY,
      rot: FINAL_TILT,
      scale: scale
    };
  }

  function placeAtSlot() {
    if (!activeLeaf) return;
    var target = slotTarget();
    if (target) {
      activeLeaf.setAttribute('transform',
        place(target.x, target.y, target.rot, target.scale));
    }
  }

  function reveal() {
    message.classList.add('visible');
    settled = true;
    falling = false;
    // The very same SVG leaf that left the branch stays exactly where it
    // landed — no fade-out, no substitute graphic, no angle reset. The cell
    // simply becomes its clickable home.
    if (slot) slot.classList.add('settled');
    // Hold the finished "一叶生财" brand picture for a calm ~1.5s beat before
    // the paper opens. No new prompt text, no redesigned tear — only the
    // dwell time before the unchanged original animation begins.
    if (!reduced) setTimeout(function () {
      if (settled && !tearing && !entered) startTear();
    }, 1500);
  }

  function release(leaf) {
    if (!leaf || locked) return;
    locked = true;                       // one click = exactly one leaf
    settled = false;
    falling = true;
    activeLeaf = leaf;
    leaf.dataset.detached = '1';
    leaf.classList.remove('swaying');

    var from = parts(leaf);

    // The same SVG leaf leaves its branch; no clone, no substitute graphic.
    fallingLayer.appendChild(leaf);

    var to = slotTarget();
    if (!to) {
      to = { x: from.x, y: from.y, rot: FINAL_TILT, scale: from.scale };
    }

    if (reduced) {
      activeLeaf.setAttribute('transform', place(to.x, to.y, to.rot, to.scale));
      settled = true;
      reveal();
      return;
    }

    var duration = 4680;                 // ~20% slower than the previous 3900ms
    var drift = Math.random() * 42 - 21; // gentle, natural arc — no straight drop
    var started = null;

    function frame(now) {
      if (started === null) started = now;
      var t = Math.min(1, (now - started) / duration);
      var base = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
      // Cubic smoothstep: the leaf eases into the character cell over a long,
      // soft tail and comes to rest without any visible snap.
      var e = base * base * base * (base * (base * 6 - 15) + 10);
      var x = from.x + (to.x - from.x) * e + Math.sin(e * Math.PI) * drift;
      var y = from.y + (to.y - from.y) * e;
      // Slower rotation: smaller amplitude, decaying faster, settled by the end.
      var wobble = Math.sin(e * Math.PI * 2) * 2.4 * (1 - e) * (1 - e) * (1 - e);
      var rot = from.rot + (to.rot - from.rot) * e + wobble;
      var scale = from.scale + (to.scale - from.scale) * e;
      leaf.setAttribute('transform', place(x, y, rot, scale));

      if (t < 1) {
        requestAnimationFrame(frame);
      } else {
        placeAtSlot();                   // exact final alignment
        reveal();
      }
    }

    setTimeout(function () { requestAnimationFrame(frame); }, 90);
  }

  function place(x, y, rot, scale) {
    return 'translate(' + x.toFixed(2) + ' ' + y.toFixed(2) + ') ' +
           'rotate(' + rot.toFixed(2) + ') scale(' + scale.toFixed(3) + ')';
  }

  // Keep the leaf exactly in its character cell after a viewport change.
  function onResize() {
    if (settled && !entered) placeAtSlot();
  }
  window.addEventListener('resize', onResize);

  /* ------------------------------------------------------------------
     Second interaction — tear the paper to reveal the real fund site.
     ------------------------------------------------------------------ */

  // Deterministic-ish jagged inner edge shared by both halves so that, when
  // closed, the two silhouettes meet exactly at the centre with no seam.
  function tearPath() {
    var w = window.innerWidth;
    var h = window.innerHeight;
    var steps = Math.max(40, Math.min(120, Math.round(h / 8)));
    var pts = [];
    var seed = 20261209;
    function rnd() { seed = (seed * 1664525 + 1013904223) % 4294967296; return seed / 4294967296; }
    // Low frequency wander + fine fibre noise, biased to stay near the centre.
    for (var i = 0; i <= steps; i++) {
      var y = h * i / steps;
      var u = i / steps;
      var wander = Math.sin(u * Math.PI * 3.1) * 9 + Math.sin(u * Math.PI * 7.3 + 1.1) * 5;
      var fibre = (rnd() - 0.5) * 7;
      var x = w / 2 + wander + fibre;
      pts.push([x, y]);
    }
    return pts;
  }

  function cl(v) { return v < 0 ? 0 : (v > 1 ? 1 : v); }
  function smooth(t) { t = cl(t); return t * t * (3 - 2 * t); }

  // The opening is created only by the two jagged paper edges moving apart.
  // `front` (0..1) is how far the tear tips have travelled from the centre
  // towards the top and bottom; `openWidth` is the gap in the open region.
  // Outside the front the two edges still coincide, so no line is ever drawn.
  function buildEdges(pts, h, front, openWidth) {
    var half = h / 2;
    var tip = 0.22;                       // soft, torn tip rather than a cut
    var left = [], right = [];
    for (var i = 0; i < pts.length; i++) {
      var x = pts[i][0], y = pts[i][1];
      var d = Math.abs(y - half) / half;  // 0 at centre, 1 at top/bottom
      var local = front <= 0 ? 0 : smooth((front - d) / tip);
      var g = openWidth * 0.5 * local;
      left.push([x - g, y]);
      right.push([x + g, y]);
    }
    return { left: left, right: right };
  }

  function polygonFrom(edge, w, h, side) {
    var s = side === 'left' ? 'polygon(0 0,' : 'polygon(';
    for (var i = 0; i < edge.length; i++) {
      s += edge[i][0].toFixed(1) + 'px ' + edge[i][1].toFixed(1) + 'px,';
    }
    return side === 'left'
      ? s + '0 ' + h + 'px)'
      : s + w + 'px ' + h + 'px,' + w + 'px 0)';
  }

  function finishTear() {
    if (entered) return;
    entered = true;
    tearing = false;

    // Thorough cleanup: remove the mask, the clones and all transition state.
    tearLayer.classList.remove('active');
    sheetLeft.innerHTML = '';
    sheetRight.innerHTML = '';
    sheetLeft.style.cssText = '';
    sheetRight.style.cssText = '';
    scene.style.display = 'none';
    tearLayer.setAttribute('aria-hidden', 'true');

    // The real page is now the interactive surface.
    siteUnder.classList.add('is-live');
    siteUnder.setAttribute('aria-hidden', 'false');
    try { siteFrame.contentWindow.focus(); } catch (e) {}

    // Keep the address bar honest: the visible document is /monitor. Any
    // in-page hash routing inside the iframe belongs to that live page.
    try { history.replaceState(null, '', '/monitor'); } catch (e) {}
    // If the user follows a real link inside the live page, mirror its path
    // in the top bar so a later refresh lands on the same page (no replay).
    if (siteFrame && !siteFrame.__urlSynced) {
      siteFrame.__urlSynced = true;
      siteFrame.addEventListener('load', function () {
        if (!entered) return;
        try {
          var loc = siteFrame.contentWindow.location;
          if (loc.pathname !== '/monitor') {
            history.replaceState(null, '', loc.pathname + loc.search + loc.hash);
          }
        } catch (e) {}
      });
    }
    document.removeEventListener('keydown', onKey);
    if (skipBtn) skipBtn.removeEventListener('click', skipTear);
    scene.removeEventListener('click', onSceneClick);
    hit.removeEventListener('click', onHitClick);
    hit.removeEventListener('keydown', onHitKey);
    if (slot) slot.removeEventListener('click', onLeafClick);
    window.removeEventListener('resize', onResize);
  }

  function skipTear() {
    if (tearing) finishTear();
  }

  function startTear() {
    if (!settled || tearing || entered) return;
    tearing = true;

    if (reduced) { finishTear(); return; }

    var w = window.innerWidth;
    var h = window.innerHeight;
    var pts = tearPath();

    // Clone the current paper — identical tree, message and fallen leaf —
    // into two halves. No screenshot, no image of the site.
    var stageClone = scene.querySelector('.stage').cloneNode(true);
    var afterClone = scene.querySelector('.after').cloneNode(true);
    sheetLeft.innerHTML = '';
    sheetRight.innerHTML = '';
    sheetLeft.appendChild(stageClone.cloneNode(true));
    sheetLeft.appendChild(afterClone.cloneNode(true));
    sheetRight.appendChild(stageClone.cloneNode(true));
    sheetRight.appendChild(afterClone.cloneNode(true));

    // Start with the two jagged edges exactly coincident: intact paper, no
    // seam and no line. The tear will open between them from the centre.
    var edges0 = buildEdges(pts, h, 0, 0);
    sheetLeft.style.clipPath = polygonFrom(edges0.left, w, h, 'left');
    sheetRight.style.clipPath = polygonFrom(edges0.right, w, h, 'right');
    sheetLeft.style.webkitClipPath = sheetLeft.style.clipPath;
    sheetRight.style.webkitClipPath = sheetRight.style.clipPath;

    tearLayer.classList.add('active');
    tearLayer.setAttribute('aria-hidden', 'false');
    // The two cloned halves now cover the page; hide the original so it does
    // not show through the widening gap as the sheets move apart.
    scene.style.visibility = 'hidden';

    document.addEventListener('keydown', onKey);
    if (skipBtn) skipBtn.addEventListener('click', skipTear);

    // One continuous gesture. The fibres part on the very first frame and the
    // two halves keep accelerating outwards until they leave the viewport.
    // There is no phase reset, no dwell and no mid-way drop in velocity — the
    // paper simply keeps tearing.
    var DURATION = 3000;
    var started = null;

    function easeOutCubic(p) { p = cl(p); return 1 - Math.pow(1 - p, 3); }
    function easeOutQuad(p) { p = cl(p); return 1 - (1 - p) * (1 - p); }

    var fullDx = w * 0.66 + 90;         // each half clears the viewport

    function frame(now) {
      if (!tearing) return;             // skipped / finished
      if (started === null) started = now;
      var t = Math.min(1, (now - started) / DURATION);

      // Tear front: runs to the top and bottom edges early, then saturates.
      var front = easeOutCubic(Math.min(1, t / 0.58));
      // Opening between the two fibrous edges: fastest at the first pull,
      // exactly how paper gives way.
      var gap = w * 0.30 * easeOutQuad(Math.min(1, t / 0.66));
      // The halves: an immediate drift plus continuous acceleration, so the
      // first 100 ms already show the paper moving apart.
      var dx = fullDx * (0.12 * t + 0.88 * Math.pow(t, 2.15));

      // Rebuild the two jagged silhouettes for this instant. Only the region
      // inside `front` is parted; beyond it the paper is still joined.
      var e = buildEdges(pts, h, front, gap);
      var lp = polygonFrom(e.left, w, h, 'left');
      var rp = polygonFrom(e.right, w, h, 'right');
      sheetLeft.style.clipPath = lp;
      sheetRight.style.clipPath = rp;
      sheetLeft.style.webkitClipPath = lp;
      sheetRight.style.webkitClipPath = rp;

      var open = dx / fullDx;
      var curl = 7 * open;              // subtle paper curl, never theatrical
      var tilt = 0.8 * open;
      sheetLeft.style.transform = 'translate3d(' + (-dx).toFixed(1) + 'px,0,0) ' +
        'rotateY(' + curl.toFixed(2) + 'deg) rotateZ(' + (-tilt).toFixed(2) + 'deg)';
      sheetRight.style.transform = 'translate3d(' + dx.toFixed(1) + 'px,0,0) ' +
        'rotateY(' + (-curl).toFixed(2) + 'deg) rotateZ(' + tilt.toFixed(2) + 'deg)';

      if (t < 1) {
        requestAnimationFrame(frame);
      } else {
        finishTear();
      }
    }
    requestAnimationFrame(frame);
  }

  function onKey(event) {
    if (!tearing) return;
    if (event.key === 'Escape' || event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      skipTear();
    }
  }

  // ---- Interaction: leaf = full ceremony, anywhere else = instant entry ----
  // Only an actual leaf on the tree counts as the animation trigger. Clicking
  // bare paper (including empty space inside the SVG) enters immediately.
  function leafAtPoint(px, py) {
    for (var i = 0; i < leaves.length; i++) {
      var leaf = leaves[i];
      if (leaf.dataset.detached) continue;
      var box = leaf.getBoundingClientRect();
      var pad = 9;                    // a little forgiveness for small leaves
      if (px >= box.left - pad && px <= box.right + pad &&
          py >= box.top - pad && py <= box.bottom + pad) return leaf;
    }
    return null;
  }

  function beginCeremony(event) {
    if (entered || tearing || falling) return;
    if (!locked) {
      var leaf = leafAtPoint(event.clientX, event.clientY) ||
                 nearestLeaf(event.clientX, event.clientY);
      if (leaf) {
        // If this is today's hidden leaf, surface the small blessing; the
        // original fall → tear → dashboard ceremony proceeds unchanged.
        var code = leaf.getAttribute && leaf.getAttribute('data-leaf');
        if (code !== null && eggCodes.indexOf(code) >= 0) showEgg(leaf);
        release(leaf);
      }
    } else if (settled) {
      startTear();                    // clicking the settled leaf tears at once
    }
  }

  function onLeafClick(event) {
    if (entered || tearing) return;
    event.stopPropagation();          // never let the bare-paper path run too
    beginCeremony(event);
  }

  function onSceneClick(event) {
    if (entered || tearing) return;
    if (slot && event.target.closest && event.target.closest('.leaf-slot')) return;
    if (!locked && leafAtPoint(event.clientX, event.clientY)) {
      beginCeremony(event);           // a real leaf: watch the whole ceremony
      return;
    }
    finishTear();                     // bare paper: instant entry
  }

  function onHitKey(event) {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    if (entered || tearing) return;
    if (!locked) release(nearestLeaf(window.innerWidth / 2, window.innerHeight / 2));
    else if (settled) startTear();
  }

  scene.addEventListener('click', onSceneClick);
  hit.addEventListener('keydown', onHitKey);
  if (slot) slot.addEventListener('click', onLeafClick);
})();
