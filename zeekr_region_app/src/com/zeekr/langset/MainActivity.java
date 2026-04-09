package com.zeekr.langset;

import android.app.Activity;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.os.Bundle;
import android.os.IBinder;
import android.os.Parcel;
import android.util.Log;

public class MainActivity extends Activity {
    private static final String TAG = "ZeekrLangSet";
    private static final String IADAPT_DESCRIPTOR = "com.zeekrlife.adaptapi.base.adapt.IAdapt";
    private static final String IINTERNAL_DESCRIPTOR = "com.zeekrlife.adaptapi.base.adapt.internal.IAdaptInternal";

    // IAdapt codes
    private static final int GET_SERVICE = 1;
    private static final int SET_PACKAGE = 2;

    // IAdaptInternal codes
    private static final int TX_SET = 1;       // set(domain, msgId, json)
    private static final int TX_GET1 = 5;      // get1(domain, ifname, msgId) -> String
    private static final int TX_SET_SYNC = 9;  // setSync(domain, msgId, json) -> String

    private String mode = "ota_status"; // ota_status | set_lang

    private ServiceConnection connection = new ServiceConnection() {
        @Override
        public void onServiceConnected(ComponentName name, IBinder service) {
            Log.i(TAG, "Connected");
            try {
                // Set package name
                transactVoid(service, IADAPT_DESCRIPTOR, SET_PACKAGE, "com.zeekr.langset");

                // Get internal service
                IBinder internal = transactGetBinder(service, IADAPT_DESCRIPTOR, GET_SERVICE, "car_internal");
                if (internal == null) {
                    Log.e(TAG, "car_internal binder is null");
                    finish();
                    return;
                }

                String desc = internal.getInterfaceDescriptor();
                Log.i(TAG, "Internal descriptor: " + desc);
                if (desc == null || desc.isEmpty()) desc = IINTERNAL_DESCRIPTOR;

                if ("ota_status".equals(mode)) {
                    queryOtaInfo(internal, desc);
                } else if ("set_lang".equals(mode)) {
                    int lang = getIntent().getIntExtra("lang", 11);
                    setLanguage(internal, desc, lang);
                }

            } catch (Exception e) {
                Log.e(TAG, "Error: " + e.toString(), e);
            }
            finish();
        }

        @Override
        public void onServiceDisconnected(ComponentName name) {}
    };

    private void queryOtaInfo(IBinder binder, String desc) throws Exception {
        Log.i(TAG, "=== Querying OTA info ===");

        // REQUEST_OTA_TSP_STATUS
        String r1 = setSync(binder, desc, "Adapt-OTA", "REQUEST_OTA_TSP_STATUS", "{}");
        Log.i(TAG, "OTA_TSP_STATUS: " + r1);

        // OTA_NEW_VERSION
        String r2 = setSync(binder, desc, "Adapt-OTA", "OTA_NEW_VERSION", "{}");
        Log.i(TAG, "OTA_NEW_VERSION: " + r2);

        // CURRENT_OTA_DESCRIPTION
        String r3 = setSync(binder, desc, "Adapt-OTA", "CURRENT_OTA_DESCRIPTION", "{}");
        Log.i(TAG, "CURRENT_OTA_DESCRIPTION: " + r3);

        // SAVE_CURRENT_VERSION
        String r4 = setSync(binder, desc, "Adapt-OTA", "SAVE_CURRENT_VERSION", "{}");
        Log.i(TAG, "SAVE_CURRENT_VERSION: " + r4);

        // SYNC_OTA_SETTING
        String r5 = setSync(binder, desc, "Adapt-OTA", "SYNC_OTA_SETTING", "{}");
        Log.i(TAG, "SYNC_OTA_SETTING: " + r5);

        // OTA_CONNECT_OTASERVICE
        String r6 = setSync(binder, desc, "Adapt-OTA", "OTA_CONNECT_OTASERVICE", "{}");
        Log.i(TAG, "OTA_CONNECT_OTASERVICE: " + r6);

        // Also read current version from Settings
        try {
            String ver = android.provider.Settings.Global.getString(
                getContentResolver(), "ota_b22_info_version");
            String curDesc = android.provider.Settings.Global.getString(
                getContentResolver(), "ota_b22_info_description");
            String curVer = android.provider.Settings.Global.getString(
                getContentResolver(), "b22_current_version");
            Log.i(TAG, "Settings ota_b22_info_version: " + ver);
            Log.i(TAG, "Settings ota_b22_info_description: " + curDesc);
            Log.i(TAG, "Settings b22_current_version: " + curVer);
        } catch (Exception e) {
            Log.w(TAG, "Settings read error: " + e);
        }

        Log.i(TAG, "=== OTA query done ===");
    }

    private void setLanguage(IBinder binder, String desc, int lang) throws Exception {
        Log.i(TAG, "Setting language to " + lang);
        String r = setSync(binder, desc, "Adapt-OTA", "SET_SYSTEM_HMI_LANGUAGE", "{\"language\":" + lang + "}");
        Log.i(TAG, "SET_SYSTEM_HMI_LANGUAGE response: " + r);
    }

    private String setSync(IBinder binder, String desc, String domain, String msgId, String json) {
        try {
            Parcel data = Parcel.obtain();
            Parcel reply = Parcel.obtain();
            data.writeInterfaceToken(desc);
            data.writeString(domain);
            data.writeString(msgId);
            data.writeString(json);
            binder.transact(TX_SET_SYNC, data, reply, 0);
            reply.readException();
            String result = reply.readString();
            data.recycle();
            reply.recycle();
            return result;
        } catch (Exception e) {
            return "ERROR: " + e.getMessage();
        }
    }

    private void transactVoid(IBinder binder, String desc, int code, String arg) throws Exception {
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        data.writeInterfaceToken(desc);
        data.writeString(arg);
        binder.transact(code, data, reply, 0);
        reply.readException();
        data.recycle();
        reply.recycle();
    }

    private IBinder transactGetBinder(IBinder binder, String desc, int code, String arg) throws Exception {
        Parcel data = Parcel.obtain();
        Parcel reply = Parcel.obtain();
        data.writeInterfaceToken(desc);
        data.writeString(arg);
        binder.transact(code, data, reply, 0);
        reply.readException();
        IBinder result = reply.readStrongBinder();
        data.recycle();
        reply.recycle();
        return result;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Intent intent = getIntent();
        if (intent != null) {
            mode = intent.getStringExtra("mode");
            if (mode == null) mode = "ota_status";
        }
        Log.i(TAG, "Mode: " + mode);

        Intent svc = new Intent();
        svc.setComponent(new ComponentName(
            "com.zeekrlife.adaptservice",
            "com.zeekrlife.adaptservice.AdaptService"));
        boolean bound = bindService(svc, connection, Context.BIND_AUTO_CREATE);
        if (!bound) { Log.e(TAG, "Bind failed"); finish(); }
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        try { unbindService(connection); } catch (Exception ignored) {}
    }
}
