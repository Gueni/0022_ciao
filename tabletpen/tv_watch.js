// TV tab: runs inside Netflix / Prime Video on the tablet. Nothing plays here – a tap on "Play" (or any
// attempt to open the player) is caught and handed to the app, which asks "Play on PC?".
(function () {
  if (window.__tptv) return;
  window.__tptv = 1;
  var NF = /netflix\.com$/.test(location.hostname);

  function idsIn(el) {                       // distinct Netflix title ids linked inside an element
    var ids = {};
    var links = el.querySelectorAll ? el.querySelectorAll('a[href*="/title/"], a[href*="jbv="], a[href*="/watch/"]') : [];
    for (var i = 0; i < links.length; i++) {
      var m = (links[i].getAttribute('href') || '').match(/(?:\/title\/|jbv=|\/watch\/)(\d{5,})/);
      if (m) ids[m[1]] = 1;
    }
    return Object.keys(ids);
  }

  function netflixTitle(btn) {
    var open = location.href.match(/[?&]jbv=(\d{5,})/);          // a title's detail window is open
    if (open && btn.closest('.previewModal--container, [data-uia*="previewModal"], [role="dialog"]')) return open[1];
    var e = btn;
    for (var hops = 0; e && hops < 25; hops++, e = e.parentElement) {
      var ids = idsIn(e);
      if (ids.length === 1) return ids[0];                         // the nearest card for exactly one title
      if (ids.length > 1) break;
    }
    return open ? open[1] : null;
  }

  function offer(url) { try { TPTV.play(url); } catch (x) {} }

  // Netflix: pressing Play opens its player page (/watch/<id>) – the backstop below catches that with
  // the exact title / episode. Prime Video: catch the Play tap itself.
  if (!NF) document.addEventListener('click', function (ev) {
    var t = ev.target;
    if (!t || !t.closest) return;
    var p = t.closest('[data-testid*="play" i], [data-automation-id*="play" i], a[href*="autoplay=1"], button[aria-label*="Play" i], a[aria-label*="Play" i]');
    if (!p) return;
    ev.preventDefault(); ev.stopImmediatePropagation();
    var href = p.getAttribute && p.getAttribute('href');
    offer(href ? new URL(href, location.href).href : location.href);
  }, true);

  // Prime Video's touch layout: drop its "Open the Prime Video app" banners (we browse here on purpose)
  if (!NF) setInterval(function () {
    var all = document.querySelectorAll('a, div, section, aside');
    for (var i = 0; i < all.length; i++) {
      var e = all[i];
      if (e.__tpHidden || e.children.length > 6) continue;
      var t = (e.textContent || '').trim();
      if (t.length < 60 && /^open (the )?prime video app/i.test(t)) {
        var box = e;                                   // climb to the banner strip (not the whole page)
        while (box.parentElement && box.parentElement !== document.body &&
               box.parentElement.getBoundingClientRect().height < 160) box = box.parentElement;
        box.style.setProperty('display', 'none', 'important');
        box.__tpHidden = e.__tpHidden = true;
      }
    }
  }, 700);

  // backstop: if a player still opens (or a video starts), stop it and offer it to the PC
  var last = '';
  function isPlay(u) { return /netflix\.com\/watch\//.test(u) || /(primevideo|amazon)\.[a-z.]+\/.*(\/watch|autoplay=1)/.test(u); }
  setInterval(function () {
    var u = location.href;
    var vs = document.querySelectorAll('video');
    for (var i = 0; i < vs.length; i++) { try { if (!vs[i].paused) vs[i].pause(); vs[i].muted = true; } catch (x) {} }
    if (isPlay(u) && u !== last) { last = u; offer(u); history.back(); }
    else if (!isPlay(u)) last = '';
  }, 250);
})();
