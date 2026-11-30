package com.ciao.tabletpen;

import android.app.Activity;
import android.graphics.Color;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

/**
 * The TV tab: browse Netflix or Prime Video right here (shows, films, seasons, details) – but nothing
 * plays on the tablet. When you press play, the tab steps back and asks "Play on PC?"; the PC then
 * opens it fullscreen.
 */
class TvView {
    private static final String UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            + "(KHTML, like Gecko) Chrome/114.0.5735.196 Safari/537.36";
    // Prime Video: an Android tablet identity gets its touch layout. Netflix refuses every Android identity
    // ("you need the app"), so it keeps the full site – just bigger, so it feels like the tablet app.
    private static final String UA_TABLET = "Mozilla/5.0 (Linux; Android 10; AGS6-W09) AppleWebKit/537.36 "
            + "(KHTML, like Gecko) Chrome/114.0.5735.196 Safari/537.36";
    // Both sites say "width=device-width", so the WebView's own zoom does nothing: the page's viewport
    // is set instead. SIZE < 1 = everything a bit smaller (more fits), and the page always fills the width.
    private static final float SIZE = 0.85f;
    private int availPx;

    private int cssWidth() {
        float d = act.getResources().getDisplayMetrics().density;
        return Math.max(360, Math.round(availPx / (d * SIZE)));
    }

    /** Sets (and keeps, if the site rewrites it) the page's viewport to our width. */
    private void fit() {
        if (web == null || availPx <= 0) return;
        web.evaluateJavascript("(function(w){window.__tpW=w;function a(){var m=document.querySelector('meta[name=viewport]');"
                + "if(!m){m=document.createElement('meta');m.name='viewport';(document.head||document.documentElement).appendChild(m);}"
                + "var c='width='+window.__tpW;if(m.content!==c)m.content=c;}a();if(!window.__tpObs&&document.head){window.__tpObs="
                + "new MutationObserver(a);window.__tpObs.observe(document.head,{childList:true,subtree:true,attributes:true,"
                + "attributeFilter:['content']});}})(" + cssWidth() + ")", null);
    }

    // The watcher that runs inside Netflix / Prime Video (assets/tv_watch.js): catches "Play" and asks the app.
    private String js;

    private String watcher() {
        if (js == null) {
            try (java.io.InputStream in = act.getAssets().open("tv_watch.js")) {
                java.io.ByteArrayOutputStream o = new java.io.ByteArrayOutputStream();
                byte[] b = new byte[8192];
                int n;
                while ((n = in.read(b)) > 0) o.write(b, 0, n);
                js = o.toString("UTF-8");
            } catch (Exception e) {
                js = "";
            }
        }
        return js;
    }

    interface Host { void tvPlay(String url); }

    private final Activity act;
    private final FrameLayout root;
    private final Host host;
    private WebView web;
    private String service;
    private boolean shown;
    private volatile String lastUrl = "";

    TvView(Activity act, FrameLayout root, Host host) {
        this.act = act;
        this.root = root;
        this.host = host;
    }

    private void ensure() {
        if (web != null) return;
        web = new WebView(act);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(true);
        s.setUserAgentString(UA);
        s.setLoadWithOverviewMode(true);                                             // wide viewport: fit to width
        s.setUseWideViewPort(true);

        web.setBackgroundColor(Color.BLACK);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);
        web.addJavascriptInterface(new Bridge(), "TPTV");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String u = r.getUrl().toString();
                String scheme = r.getUrl().getScheme();
                if (!"https".equals(scheme) && !"http".equals(scheme)) {
                    // the mobile site tries to hand "Play" to the phone app: offer it to the PC instead
                    if (u.startsWith("intent:") || "primevideo".equals(scheme) || "aiv".equals(scheme) || "nflx".equals(scheme)) {
                        java.util.regex.Matcher m = java.util.regex.Pattern.compile("S\\.browser_fallback_url=([^;]+)").matcher(u);
                        String page = m.find() ? android.net.Uri.decode(m.group(1)) : lastUrl;
                        if (page != null && page.startsWith("http")) host.tvPlay(page);
                    }
                    return true;                                                         // never jump to other apps
                }
                if (otherService(u)) return true;                                        // the other service's leftovers
                if (u.matches(".*netflix\\.com/watch/.*") || u.matches(".*(primevideo|amazon)\\.[a-z.]+/.*(/watch|autoplay=1).*")) {
                    host.tvPlay(u);                                                      // full page loads too
                    return true;
                }
                return false;
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (otherService(url)) { v.loadUrl(home()); return; }
                if (clearOnLoad) { clearOnLoad = false; v.clearHistory(); }                // "back" stays inside this service
                v.evaluateJavascript(watcher(), null);
                fit();
            }

            @Override
            public void doUpdateVisitedHistory(WebView v, String url, boolean reload) {
                lastUrl = url;                                                           // also in-page navigation
                fit();
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(PermissionRequest req) {
                req.deny();                                                              // no playback here
            }
        });
        web.setVisibility(View.INVISIBLE);
        root.addView(web);
    }

    void show(boolean on, String svc, int leftPx, int bottomPx) {
        ensure();
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT);
        lp.leftMargin = leftPx;
        lp.bottomMargin = bottomPx;
        web.setLayoutParams(lp);
        shown = on;
        web.setVisibility(on ? View.VISIBLE : View.INVISIBLE);
        int rootW = root.getWidth() > 0 ? root.getWidth() : act.getResources().getDisplayMetrics().widthPixels;
        availPx = rootW - leftPx;
        if (on && svc != null && !svc.equals(service)) {
            service = svc;
            web.stopLoading();
            web.getSettings().setUserAgentString("prime".equals(svc) ? UA_TABLET : UA);
            clearOnLoad = true;
            web.loadUrl(home());
        } else if (on) {
            fit();                                                                       // the space may have changed
        }
        if (on) web.requestFocus();
    }

    private boolean clearOnLoad;

    /** A page of the service we are NOT showing (e.g. a late Netflix redirect after switching to Prime). */
    private boolean otherService(String u) {
        if (u == null || service == null) return false;
        boolean nf = u.contains("netflix.com"), pv = u.contains("primevideo.") || u.contains("amazon.");
        return "prime".equals(service) ? nf : pv;
    }

    private String home() {
        return "prime".equals(service) ? "https://www.primevideo.com/" : "https://www.netflix.com/browse";
    }

    void nav(String cmd) {
        if (web == null) return;
        if ("home".equals(cmd) || otherService(lastUrl)) web.loadUrl(home());
        else if (web.canGoBack()) web.goBack();
        else web.loadUrl(home());
    }

    /** "Play on PC" for whatever page is open (a title page plays that title). */
    String currentUrl() {
        return lastUrl == null ? "" : lastUrl;
    }

    boolean back() {
        if (web != null && shown && web.canGoBack()) {
            web.goBack();
            return true;
        }
        return false;
    }

    class Bridge {
        @JavascriptInterface
        public void play(String url) {
            host.tvPlay(url);
        }
    }
}
