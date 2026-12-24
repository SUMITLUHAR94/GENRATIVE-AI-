package run.cloud.sda_kd.app;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.os.Binder;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Parcel;
import android.os.RemoteException;
import android.view.Gravity;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.util.TypedValue;

import java.util.List;

/**
 * Lightweight Trusted Web Activity launcher for SDA: Study & Discovery AI.
 *
 * Uses Chrome Custom Tabs / TWA so Google Sign-In works natively without
 * WebView disallowed_useragent errors, supports PDF file uploads, and runs
 * fullscreen once https://sda-kd.cloud.run/.well-known/assetlinks.json verifies.
 */
public class MainActivity extends Activity {

    private static final String SITE_ORIGIN = "https://sda-kd.cloud.run";
    private static final String APP_URL = "https://sda-kd.cloud.run/?source=app";

    private static final String ACTION_CUSTOM_TABS_SERVICE =
            "android.support.customtabs.action.CustomTabsService";
    private static final String DESCRIPTOR_SERVICE =
            "android.support.customtabs.ICustomTabsService";
    private static final String DESCRIPTOR_CALLBACK =
            "android.support.customtabs.ICustomTabsCallback";

    private static final int TRANSACTION_WARMUP = 2;
    private static final int TRANSACTION_NEW_SESSION = 3;
    private static final int TRANSACTION_VALIDATE_RELATIONSHIP = 9;
    private static final int RELATION_HANDLE_ALL_URLS = 2;

    private static final String EXTRA_SESSION = "android.support.customtabs.extra.SESSION";
    private static final String EXTRA_LAUNCH_TWA =
            "android.support.customtabs.extra.LAUNCH_AS_TRUSTED_WEB_ACTIVITY";
    private static final String EXTRA_TOOLBAR_COLOR =
            "android.support.customtabs.extra.TOOLBAR_COLOR";
    private static final String EXTRA_NAVIGATION_BAR_COLOR =
            "android.support.customtabs.extra.NAVIGATION_BAR_COLOR";
    private static final String EXTRA_ENABLE_URLBAR_HIDING =
            "android.support.customtabs.extra.ENABLE_URLBAR_HIDING";
    private static final String EXTRA_TITLE_VISIBILITY =
            "android.support.customtabs.extra.TITLE_VISIBILITY";
    private static final String EXTRA_COLOR_SCHEME =
            "androidx.browser.customtabs.extra.COLOR_SCHEME";
    private static final String EXTRA_ORIGIN =
            "android.support.customtabs.extra.ORIGIN";

    private static final int COLOR_CRIMSON = 0xFF7F1D1D;
    private static final int COLOR_OBSIDIAN = 0xFF120406;
    private static final int COLOR_GOLD = 0xFFFDE68A;
    private static final int COLOR_MUTED = 0xCCFFFFFF;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Binder callbackBinder = new Binder() {
        @Override
        protected boolean onTransact(int code, Parcel data, Parcel reply, int flags)
                throws RemoteException {
            if (code == INTERFACE_TRANSACTION) {
                reply.writeString(DESCRIPTOR_CALLBACK);
                return true;
            }
            if (code == 1 || code == 2 || code == 3 || code == 4 || code == 5 || code == 7 || code == 8 || code == 9 || code == 10 || code == 11) {
                if (reply != null) {
                    reply.writeNoException();
                }
                return true;
            }
            return super.onTransact(code, data, reply, flags);
        }
    };

    private ServiceConnection serviceConnection;
    private boolean serviceBound = false;
    private boolean launchDispatched = false;
    private boolean hasLeftForBrowser = false;
    private String customTabsPackage = null;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        buildSplashView();

        // Handle deep links opened into the app
        String targetUrl = resolveInitialUrl(getIntent());
        customTabsPackage = findCustomTabsPackage(this);

        if (customTabsPackage == null) {
            dispatchBrowserFallback(targetUrl);
            return;
        }

        final String urlToOpen = targetUrl;
        serviceConnection = new ServiceConnection() {
            @Override
            public void onServiceConnected(ComponentName name, IBinder service) {
                if (launchDispatched) return;
                boolean sessionReady = false;
                try {
                    callWarmup(service);
                    sessionReady = callNewSession(service, callbackBinder);
                    if (sessionReady) {
                        callValidateRelationship(service, callbackBinder, Uri.parse(SITE_ORIGIN));
                    }
                } catch (Throwable ignored) {
                    sessionReady = false;
                }
                final boolean ready = sessionReady;
                handler.postDelayed(() -> launchTrustedWebActivity(urlToOpen, ready), 220L);
            }

            @Override
            public void onServiceDisconnected(ComponentName name) {
                serviceBound = false;
            }
        };

        try {
            Intent bindIntent = new Intent(ACTION_CUSTOM_TABS_SERVICE);
            bindIntent.setPackage(customTabsPackage);
            serviceBound = bindService(bindIntent, serviceConnection, Context.BIND_AUTO_CREATE);
        } catch (Throwable ignored) {
            serviceBound = false;
        }

        // Safety fallback if CustomTabsService binding hangs or is refused
        handler.postDelayed(() -> {
            if (!launchDispatched) {
                launchTrustedWebActivity(urlToOpen, false);
            }
        }, 950L);
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (launchDispatched) {
            hasLeftForBrowser = true;
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (hasLeftForBrowser) {
            finish();
        }
    }

    @Override
    protected void onDestroy() {
        handler.removeCallbacksAndMessages(null);
        if (serviceBound && serviceConnection != null) {
            try {
                unbindService(serviceConnection);
            } catch (Throwable ignored) {
            }
            serviceBound = false;
        }
        super.onDestroy();
    }

    private void buildSplashView() {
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
                LinearLayout.LayoutParams.WRAP_CONTENT
        );
        subLp.topMargin = dp(6);
        sub.setLayoutParams(subLp);
        sub.setGravity(Gravity.CENTER);
        root.addView(sub);

        setContentView(root);
    }

    private int dp(int value) {
        return Math.round(TypedValue.applyDimension(
                TypedValue.COMPLEX_UNIT_DIP, value, getResources().getDisplayMetrics()));
    }

    private String resolveInitialUrl(Intent intent) {
        if (intent != null && Intent.ACTION_VIEW.equals(intent.getAction())) {
            Uri data = intent.getData();
            if (data != null && "https".equalsIgnoreCase(data.getScheme())
                    && "sda-kd.cloud.run".equalsIgnoreCase(data.getHost())) {
                return data.toString();
            }
        }
        return APP_URL;
    }

    private void launchTrustedWebActivity(String url, boolean hasVerifiedSession) {
        if (launchDispatched) return;
        launchDispatched = true;

        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            if (customTabsPackage != null) {
                intent.setPackage(customTabsPackage);
            }
            Bundle extras = new Bundle();
            extras.putBinder(EXTRA_SESSION, hasVerifiedSession ? callbackBinder : null);
            intent.putExtras(extras);
            intent.putExtra(EXTRA_LAUNCH_TWA, true);
            intent.putExtra(EXTRA_TOOLBAR_COLOR, COLOR_CRIMSON);
            intent.putExtra(EXTRA_NAVIGATION_BAR_COLOR, COLOR_OBSIDIAN);
            intent.putExtra(EXTRA_ENABLE_URLBAR_HIDING, true);
            intent.putExtra(EXTRA_TITLE_VISIBILITY, 0);
            intent.putExtra(EXTRA_COLOR_SCHEME, 2); // dark system chrome matches splash
            intent.putExtra(EXTRA_ORIGIN, Uri.parse(SITE_ORIGIN));
            startActivity(intent);
        } catch (Throwable err) {
            dispatchBrowserFallback(url);
        }
    }

    private void dispatchBrowserFallback(String url) {
        launchDispatched = true;
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(intent);
        } catch (Throwable ignored) {
        }
        finish();
    }

    private static String findCustomTabsPackage(Context context) {
        PackageManager pm = context.getPackageManager();
        String[] preferred = {
            "com.android.chrome",
            "com.chrome.beta",
            "com.chrome.dev",
            "com.microsoft.emmx",
            "com.brave.browser",
            "com.opera.browser",
            "org.mozilla.firefox"
        };
        for (String pkg : preferred) {
            Intent serviceIntent = new Intent(ACTION_CUSTOM_TABS_SERVICE);
            serviceIntent.setPackage(pkg);
            List<ResolveInfo> resolved = pm.queryIntentServices(serviceIntent, 0);
            if (resolved != null && !resolved.isEmpty()) {
                return pkg;
            }
        }
        Intent anyService = new Intent(ACTION_CUSTOM_TABS_SERVICE);
        List<ResolveInfo> services = pm.queryIntentServices(anyService, 0);
        if (services != null && !services.isEmpty() && services.get(0).serviceInfo != null) {
            return services.get(0).serviceInfo.packageName;
        }
        return null;
    }

    private static void callWarmup(IBinder service) throws RemoteException {
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        try {
            data.writeInterfaceToken(DESCRIPTOR_SERVICE);
            data.writeLong(0L);
            service.transact(TRANSACTION_WARMUP, data, reply, 0);
            reply.readException();
        } finally {
            reply.recycle();
            data.recycle();
        }
    }

    private static boolean callNewSession(IBinder service, IBinder callback) throws RemoteException {
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        try {
            data.writeInterfaceToken(DESCRIPTOR_SERVICE);
            data.writeStrongBinder(callback);
            service.transact(TRANSACTION_NEW_SESSION, data, reply, 0);
            reply.readException();
            return reply.readInt() != 0;
        } finally {
            reply.recycle();
            data.recycle();
        }
    }

    private static void callValidateRelationship(IBinder service, IBinder callback, Uri origin)
            throws RemoteException {
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        try {
            data.writeInterfaceToken(DESCRIPTOR_SERVICE);
            data.writeStrongBinder(callback);
            data.writeInt(RELATION_HANDLE_ALL_URLS);
            data.writeInt(1);
            origin.writeToParcel(data, 0);
            data.writeInt(0); // null Bundle extras
            service.transact(TRANSACTION_VALIDATE_RELATIONSHIP, data, reply, 0);
            reply.readException();
        } finally {
            reply.recycle();
            data.recycle();
        }
    }
}
