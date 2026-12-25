package run.cloud.sda_kd.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Insets;
import android.media.AudioAttributes;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.util.Base64;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.util.Locale;

/**
 * Standalone native Android application container for SDA: Study & Discovery AI.
 *
 * Runs the entire app inside its own Android window and process (no Chrome browser shell),
 * with native Ember Compass splash overlay, Android 15 edge-to-edge safe-area insets,
 * native PDF/DOCX/TXT file chooser, native Downloads export, native TTS fallback,
 * offline retry UI, and a 1-tap Google Sign-In bridge.
 */
public class MainActivity extends Activity {

    private static final String APP_HOST = "sda-kd.cloud.run";
    private static final String APP_URL = "https://sda-kd.cloud.run/?source=app&native=1";
    private static final String APP_AUTH_URL = "https://sda-kd.cloud.run/app-auth";
    private static final int FILE_CHOOSER_REQUEST_CODE = 1001;

    private static final int COLOR_CRIMSON = 0xFF7F1D1D;
    private static final int COLOR_OBSIDIAN = 0xFF120406;
    private static final int COLOR_GOLD = 0xFFFDE68A;
    private static final int COLOR_MUTED = 0xCCFFFFFF;

    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private WebView webView;
    private View statusBarSpacer;
    private View navBarSpacer;
    private View splashOverlay;
    private View offlineOverlay;
    private boolean splashDismissed = false;
    private ValueCallback<Uri[]> filePathCallback;
    private TextToSpeech ttsEngine;
    private boolean ttsReady = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        LinearLayout shell = new LinearLayout(this);
        shell.setOrientation(LinearLayout.VERTICAL);
        shell.setBackgroundColor(COLOR_OBSIDIAN);

        statusBarSpacer = new View(this);
        statusBarSpacer.setBackgroundColor(COLOR_CRIMSON);
        shell.addView(statusBarSpacer, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0));

        FrameLayout content = new FrameLayout(this);
        content.setBackgroundColor(COLOR_OBSIDIAN);

        webView = new WebView(this);
        webView.setBackgroundColor(COLOR_OBSIDIAN);
        content.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));

        offlineOverlay = buildOfflineOverlay();
        offlineOverlay.setVisibility(View.GONE);
        content.addView(offlineOverlay, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));

        splashOverlay = buildSplashOverlay();
        content.addView(splashOverlay, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));

        shell.addView(content, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f));

        navBarSpacer = new View(this);
        navBarSpacer.setBackgroundColor(0xFFFFFAF4);
        shell.addView(navBarSpacer, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0));

        applySystemBarColors(COLOR_CRIMSON, 0xFFFFFAF4);
        setContentView(shell);

        // Apply exact safe-area insets (critical on Android 15 / API 35 mandatory edge-to-edge)
        shell.setOnApplyWindowInsetsListener((v, insets) -> {
            int top = 0;
            int bottom = 0;
            int left = 0;
            int right = 0;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Insets sys = insets.getInsets(
                        WindowInsets.Type.systemBars()
                                | WindowInsets.Type.displayCutout()
                                | WindowInsets.Type.ime());
                top = sys.top;
                bottom = sys.bottom;
                left = sys.left;
                right = sys.right;
            } else {
                top = insets.getSystemWindowInsetTop();
                bottom = insets.getSystemWindowInsetBottom();
                left = insets.getSystemWindowInsetLeft();
                right = insets.getSystemWindowInsetRight();
            }
            ViewGroup.LayoutParams topLp = statusBarSpacer.getLayoutParams();
            if (topLp.height != top) {
                topLp.height = top;
                statusBarSpacer.setLayoutParams(topLp);
            }
            ViewGroup.LayoutParams botLp = navBarSpacer.getLayoutParams();
            if (botLp.height != bottom) {
                botLp.height = bottom;
                navBarSpacer.setLayoutParams(botLp);
            }
            content.setPadding(left, 0, right, 0);
            return Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
                    ? WindowInsets.CONSUMED
                    : insets.consumeSystemWindowInsets();
        });
        shell.requestApplyInsets();

        configureWebView();
        initNativeTts();

        // Failsafe: hide native splash overlay even on very slow mobile connections
        mainHandler.postDelayed(this::dismissSplash, 5000L);

        if (savedInstanceState != null) {
            webView.restoreState(savedInstanceState);
        } else {
            webView.loadUrl(resolveInitialUrl(getIntent()));
        }
        handleIncomingAuthIntent(getIntent());
    }

    private void initNativeTts() {
        try {
            ttsEngine = new TextToSpeech(this, status -> {
                if (status == TextToSpeech.SUCCESS && ttsEngine != null) {
                    ttsReady = true;
                    try {
                        ttsEngine.setAudioAttributes(new AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_ASSISTANT)
                                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                                .build());
                        ttsEngine.setSpeechRate(1.02f);
                    } catch (Throwable ignored) {}
                    ttsEngine.setOnUtteranceProgressListener(new UtteranceProgressListener() {
                        @Override
                        public void onStart(String utteranceId) {}

                        @Override
                        public void onDone(String utteranceId) {
                            mainHandler.post(() -> {
                                if (webView != null) {
                                    webView.evaluateJavascript("if (window.__sdaOnNativeSpeechDone) { window.__sdaOnNativeSpeechDone(); }", null);
                                }
                            });
                        }

                        @Override
                        public void onError(String utteranceId) {
                            mainHandler.post(() -> {
                                if (webView != null) {
                                    webView.evaluateJavascript("if (window.__sdaOnNativeSpeechDone) { window.__sdaOnNativeSpeechDone(); }", null);
                                }
                            });
                        }
                    });
                }
            });
        } catch (Throwable ignored) {
            ttsReady = false;
        }
    }

    private void applySystemBarColors(int statusColor, int navColor) {
        if (statusBarSpacer != null) {
            statusBarSpacer.setBackgroundColor(statusColor);
        }
        if (navBarSpacer != null) {
            navBarSpacer.setBackgroundColor(navColor);
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            getWindow().setStatusBarColor(statusColor);
            getWindow().setNavigationBarColor(navColor);
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController ctrl = getWindow().getInsetsController();
            if (ctrl != null) {
                boolean lightStatus = isColorLight(statusColor);
                boolean lightNav = isColorLight(navColor);
                int statusMask = lightStatus ? WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS : 0;
                int navMask = lightNav ? WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS : 0;
                ctrl.setSystemBarsAppearance(statusMask, WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS);
                ctrl.setSystemBarsAppearance(navMask, WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS);
            }
        }
    }

    private static boolean isColorLight(int color) {
        double lum = (0.299 * Color.red(color) + 0.587 * Color.green(color) + 0.114 * Color.blue(color)) / 255.0;
        return lum > 0.62;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (handleIncomingAuthIntent(intent)) {
            return;
        }
        String url = resolveInitialUrl(intent);
        if (url != null && webView != null && intent != null && Intent.ACTION_VIEW.equals(intent.getAction())) {
            webView.loadUrl(url);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        if (webView != null) {
            webView.saveState(outState);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == FILE_CHOOSER_REQUEST_CODE) {
            if (filePathCallback == null) return;
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int count = data.getClipData().getItemCount();
                    results = new Uri[count];
                    for (int i = 0; i < count; i++) {
                        results[i] = data.getClipData().getItemAt(i).getUri();
                    }
                } else if (data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
            }
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (webView != null) webView.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) webView.onResume();
    }

    @Override
    protected void onStop() {
        super.onStop();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onDestroy() {
        mainHandler.removeCallbacksAndMessages(null);
        if (ttsEngine != null) {
            try {
                ttsEngine.stop();
                ttsEngine.shutdown();
            } catch (Throwable ignored) {}
            ttsEngine = null;
            ttsReady = false;
        }
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    private void configureWebView() {
        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setAllowContentAccess(true);
        s.setAllowFileAccess(false);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        s.setUserAgentString(s.getUserAgentString() + " SDAApp/1.4.0");
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        }

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            cm.setAcceptThirdPartyCookies(webView, true);
        }

        webView.addJavascriptInterface(new SDANativeBridge(), "SDAAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri == null) return false;
                String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase();
                String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase();

                if ("sdaai".equals(scheme)) {
                    handleIncomingAuthIntent(new Intent(Intent.ACTION_VIEW, uri));
                    return true;
                }
                if ("https".equals(scheme) && APP_HOST.equals(host)) {
                    if ("/download/apk".equals(uri.getPath())) {
                        openExternal(uri);
                        return true;
                    }
                    return false;
                }
                if ("https".equals(scheme) && host.endsWith("firebaseapp.com")) {
                    return false;
                }
                if ("http".equals(scheme) || "https".equals(scheme) || "mailto".equals(scheme) || "tel".equals(scheme)) {
                    openExternal(uri);
                    return true;
                }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                if (offlineOverlay.getVisibility() == View.VISIBLE) {
                    offlineOverlay.setVisibility(View.GONE);
                }
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                CookieManager.getInstance().flush();
                mainHandler.postDelayed(MainActivity.this::dismissSplash, 260L);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    dismissSplash();
                    offlineOverlay.setVisibility(View.VISIBLE);
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(
                    WebView view,
                    ValueCallback<Uri[]> callback,
                    FileChooserParams fileChooserParams
            ) {
                if (filePathCallback != null) {
                    filePathCallback.onReceiveValue(null);
                }
                filePathCallback = callback;

                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                        "application/pdf",
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        "text/plain"
                });
                if (fileChooserParams != null && fileChooserParams.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) {
                    intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                }
                try {
                    startActivityForResult(
                            Intent.createChooser(intent, "Select Study Notes (PDF, DOCX, TXT)"),
                            FILE_CHOOSER_REQUEST_CODE);
                    return true;
                } catch (ActivityNotFoundException e) {
                    filePathCallback = null;
                    Toast.makeText(MainActivity.this, "No file picker found on this device.", Toast.LENGTH_SHORT).show();
                    return false;
                }
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition, String mimeType, long contentLength) {
                if (url != null && url.startsWith("https://")) {
                    openExternal(Uri.parse(url));
                }
            }
        });
    }

    private View buildSplashOverlay() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setBackgroundColor(COLOR_OBSIDIAN);
        int pad = dp(28);
        root.setPadding(pad, pad, pad, pad);

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.splash_logo);
        LinearLayout.LayoutParams logoLp = new LinearLayout.LayoutParams(dp(116), dp(116));
        logoLp.bottomMargin = dp(18);
        logo.setLayoutParams(logoLp);
        root.addView(logo);

        TextView title = new TextView(this);
        title.setText("SDA");
        title.setTextColor(COLOR_GOLD);
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 34);
        title.setLetterSpacing(0.16f);
        title.setGravity(Gravity.CENTER);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("Study & Discovery AI");
        sub.setTextColor(COLOR_MUTED);
        sub.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        subLp.topMargin = dp(6);
        subLp.bottomMargin = dp(24);
        sub.setLayoutParams(subLp);
        sub.setGravity(Gravity.CENTER);
        root.addView(sub);

        ProgressBar pb = new ProgressBar(this, null, android.R.attr.progressBarStyleSmall);
        root.addView(pb);

        return root;
    }

    private View buildOfflineOverlay() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setBackgroundColor(COLOR_OBSIDIAN);
        int pad = dp(32);
        root.setPadding(pad, pad, pad, pad);

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.splash_logo);
        LinearLayout.LayoutParams logoLp = new LinearLayout.LayoutParams(dp(84), dp(84));
        logoLp.bottomMargin = dp(18);
        logo.setLayoutParams(logoLp);
        root.addView(logo);

        TextView title = new TextView(this);
        title.setText("No Internet Connection");
        title.setTextColor(Color.WHITE);
        title.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        title.setGravity(Gravity.CENTER);
        root.addView(title);

        TextView msg = new TextView(this);
        msg.setText("Check your mobile data or Wi-Fi and tap Retry to open SDA AI.");
        msg.setTextColor(COLOR_MUTED);
        msg.setTextSize(TypedValue.COMPLEX_UNIT_SP, 14);
        msg.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams msgLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        msgLp.topMargin = dp(8);
        msgLp.bottomMargin = dp(22);
        msg.setLayoutParams(msgLp);
        root.addView(msg);

        Button retry = new Button(this);
        retry.setText("Retry");
        retry.setTextColor(Color.WHITE);
        retry.setBackgroundColor(COLOR_CRIMSON);
        retry.setPadding(dp(28), dp(12), dp(28), dp(12));
        retry.setOnClickListener(v -> {
            offlineOverlay.setVisibility(View.GONE);
            webView.loadUrl(APP_URL);
        });
        root.addView(retry);

        return root;
    }

    private void dismissSplash() {
        if (splashDismissed || splashOverlay == null) return;
        splashDismissed = true;
        splashOverlay.animate()
                .alpha(0f)
                .setDuration(300L)
                .withEndAction(() -> splashOverlay.setVisibility(View.GONE))
                .start();
    }

    private String resolveInitialUrl(Intent intent) {
        if (intent != null && Intent.ACTION_VIEW.equals(intent.getAction())) {
            Uri data = intent.getData();
            if (data != null && "https".equalsIgnoreCase(data.getScheme())
                    && APP_HOST.equalsIgnoreCase(data.getHost())) {
                return data.toString();
            }
        }
        return APP_URL;
    }

    private boolean handleIncomingAuthIntent(Intent intent) {
        if (intent == null || intent.getData() == null) return false;
        Uri data = intent.getData();
        if (!"sdaai".equalsIgnoreCase(data.getScheme()) || !"auth".equalsIgnoreCase(data.getHost())) {
            return false;
        }
        final String googleIdToken = data.getQueryParameter("gid");
        final String errMsg = data.getQueryParameter("error");
        mainHandler.post(() -> {
            if (webView == null) return;
            String js = "if (window.__sdaCompleteNativeGoogleAuth) { window.__sdaCompleteNativeGoogleAuth("
                    + JSONObject.quote(googleIdToken == null ? "" : googleIdToken) + ", "
                    + JSONObject.quote(errMsg == null ? "" : errMsg) + "); }";
            webView.evaluateJavascript(js, null);
        });
        return true;
    }

    private void openExternal(Uri uri) {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            startActivity(intent);
        } catch (Throwable ignored) {
            Toast.makeText(this, "No app available to open this link.", Toast.LENGTH_SHORT).show();
        }
    }

    private void openGoogleSignInBridge() {
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(APP_AUTH_URL));
            intent.setPackage("com.android.chrome");
            Bundle extras = new Bundle();
            extras.putBinder("android.support.customtabs.extra.SESSION", null);
            intent.putExtras(extras);
            intent.putExtra("android.support.customtabs.extra.TOOLBAR_COLOR", COLOR_CRIMSON);
            intent.putExtra("android.support.customtabs.extra.TITLE_VISIBILITY", 1);
            startActivity(intent);
        } catch (Throwable ignored) {
            openExternal(Uri.parse(APP_AUTH_URL));
        }
    }

    private int dp(int value) {
        return Math.round(TypedValue.applyDimension(
                TypedValue.COMPLEX_UNIT_DIP, value, getResources().getDisplayMetrics()));
    }

    private class SDANativeBridge {
        @JavascriptInterface
        public boolean isNativeApp() {
            return true;
        }

        @JavascriptInterface
        public String getAppVersion() {
            return "1.0.0";
        }

        @JavascriptInterface
        public boolean hasVoiceForLanguage(final String langCode) {
            if (!ttsReady || ttsEngine == null) return false;
            try {
                String tag = (langCode == null || langCode.trim().isEmpty()) ? "en-IN" : langCode.trim();
                Locale loc = Locale.forLanguageTag(tag);
                return ttsEngine.isLanguageAvailable(loc) >= TextToSpeech.LANG_AVAILABLE;
            } catch (Throwable ignored) {
                return false;
            }
        }

        @JavascriptInterface
        public boolean speakText(final String text, final String langCode) {
            if (!ttsReady || ttsEngine == null || text == null || text.trim().isEmpty()) {
                return false;
            }
            mainHandler.post(() -> {
                if (ttsEngine == null || !ttsReady) return;
                try {
                    if (langCode != null && !langCode.trim().isEmpty()) {
                        Locale loc = Locale.forLanguageTag(langCode.trim());
                        int res = ttsEngine.isLanguageAvailable(loc);
                        if (res >= TextToSpeech.LANG_AVAILABLE) {
                            ttsEngine.setLanguage(loc);
                        } else {
                            ttsEngine.setLanguage(Locale.forLanguageTag("en-IN"));
                        }
                    }
                    String trimmed = text.length() > 3600 ? text.substring(0, 3600) : text;
                    ttsEngine.speak(trimmed, TextToSpeech.QUEUE_FLUSH, null, "sda_tts_" + System.currentTimeMillis());
                } catch (Throwable ignored) {}
            });
            return true;
        }

        @JavascriptInterface
        public void stopSpeech() {
            mainHandler.post(() -> {
                if (ttsEngine != null) {
                    try {
                        ttsEngine.stop();
                    } catch (Throwable ignored) {}
                }
            });
        }

        @JavascriptInterface
        public void setThemeColors(final String statusHex, final String navHex) {
            mainHandler.post(() -> {
                try {
                    int sColor = (statusHex != null && !statusHex.isEmpty())
                            ? Color.parseColor(statusHex)
                            : COLOR_CRIMSON;
                    int nColor = (navHex != null && !navHex.isEmpty())
                            ? Color.parseColor(navHex)
                            : COLOR_OBSIDIAN;
                    applySystemBarColors(sColor, nColor);
                } catch (IllegalArgumentException ignored) {
                }
            });
        }

        @JavascriptInterface
        public void signInWithGoogle() {
            mainHandler.post(MainActivity.this::openGoogleSignInBridge);
        }

        @JavascriptInterface
        public void showToast(final String message) {
            if (message == null || message.isEmpty()) return;
            mainHandler.post(() -> Toast.makeText(MainActivity.this, message, Toast.LENGTH_SHORT).show());
        }

        @JavascriptInterface
        public boolean saveBlobDownload(final String base64Data, final String filename, final String mimeType) {
            if (base64Data == null || base64Data.isEmpty()) return false;
            final String safeName = (filename == null || filename.trim().isEmpty())
                    ? "sda_download.pdf"
                    : filename.replaceAll("[^a-zA-Z0-9._-]", "_");
            final String safeMime = (mimeType == null || mimeType.trim().isEmpty())
                    ? "application/octet-stream"
                    : mimeType;
            try {
                byte[] bytes = Base64.decode(base64Data, Base64.DEFAULT);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    ContentValues values = new ContentValues();
                    values.put(MediaStore.Downloads.DISPLAY_NAME, safeName);
                    values.put(MediaStore.Downloads.MIME_TYPE, safeMime);
                    values.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                    ContentResolver resolver = getContentResolver();
                    Uri uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values);
                    if (uri == null) return false;
                    try (OutputStream out = resolver.openOutputStream(uri)) {
                        if (out == null) return false;
                        out.write(bytes);
                    }
                } else {
                    File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                    if (!dir.exists()) dir.mkdirs();
                    File outFile = new File(dir, safeName);
                    try (FileOutputStream fos = new FileOutputStream(outFile)) {
                        fos.write(bytes);
                    }
                }
                mainHandler.post(() -> Toast.makeText(
                        MainActivity.this, "Saved to Downloads: " + safeName, Toast.LENGTH_LONG).show());
                return true;
            } catch (Throwable err) {
                mainHandler.post(() -> Toast.makeText(
                        MainActivity.this, "Could not save file: " + err.getMessage(), Toast.LENGTH_LONG).show());
                return false;
            }
        }

        @JavascriptInterface
        public void requestNotificationPermission() {
            if (Build.VERSION.SDK_INT >= 33) {
                mainHandler.post(() -> {
                    try {
                        if (checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
                            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 7001);
                        }
                    } catch (Throwable ignored) {}
                });
            }
        }

        @JavascriptInterface
        public void showNativeNotification(final String title, final String body) {
            mainHandler.post(() -> StudyReminderReceiver.showNotification(
                    MainActivity.this,
                    (int) (System.currentTimeMillis() & 0x0FFFFFFF),
                    title,
                    body
            ));
        }

        @JavascriptInterface
        public boolean syncScheduleReminders(final String blocksJson, final int leadMin, final boolean enabled) {
            try {
                SharedPreferences prefs = getSharedPreferences("sda_reminders", MODE_PRIVATE);
                int prevCount = prefs.getInt("alarm_count", 0);
                for (int i = 0; i < prevCount; i++) {
                    StudyReminderReceiver.cancelAlarm(MainActivity.this, 4100 + i);
                }
                if (!enabled || blocksJson == null || blocksJson.trim().isEmpty()) {
                    prefs.edit().putInt("alarm_count", 0).apply();
                    return true;
                }
                if (Build.VERSION.SDK_INT >= 33) {
                    if (checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
                        requestNotificationPermission();
                    }
                }
                JSONArray arr = new JSONArray(blocksJson);
                int safeLead = Math.max(0, Math.min(60, leadMin));
                int scheduled = 0;
                for (int i = 0; i < arr.length() && scheduled < 16; i++) {
                    JSONObject b = arr.optJSONObject(i);
                    if (b == null || !b.optBoolean("reminder", false)) continue;
                    String start = b.optString("start", "");
                    String[] parts = start.split(":");
                    if (parts.length != 2) continue;
                    int h = Integer.parseInt(parts[0].trim());
                    int m = Integer.parseInt(parts[1].trim());
                    int totalMin = h * 60 + m - safeLead;
                    while (totalMin < 0) totalMin += 1440;
                    totalMin %= 1440;
                    String label = b.optString("label", "Study Block");
                    String end = b.optString("end", "");
                    String body = safeLead > 0
                            ? "Starts in " + safeLead + " min (" + start + "–" + end + ")"
                            : "Time to begin (" + start + "–" + end + ")";
                    StudyReminderReceiver.scheduleDaily(
                            MainActivity.this,
                            4100 + scheduled,
                            totalMin / 60,
                            totalMin % 60,
                            label,
                            body,
                            false
                    );
                    scheduled++;
                }
                prefs.edit().putInt("alarm_count", scheduled).apply();
                return true;
            } catch (Throwable ignored) {
                return false;
            }
        }
    }
}
