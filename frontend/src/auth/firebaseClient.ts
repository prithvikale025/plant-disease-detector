import { initializeApp, getApps, type FirebaseApp } from "firebase/app";
import {
  browserSessionPersistence,
  getAuth,
  onIdTokenChanged,
  setPersistence,
  signInWithCustomToken,
  signOut as firebaseSignOut,
  type Auth,
} from "firebase/auth";
import type { FirebasePublicConfig } from "../types";

export interface FirebaseClient {
  signInWithToken: (customToken: string) => Promise<string>;
  subscribeIdToken: (callback: (idToken: string | null) => void) => () => void;
  signOut: () => Promise<void>;
}

let cachedAuth: Auth | null = null;
let cachedProjectId: string | null = null;

async function getFirebaseAuth(config: FirebasePublicConfig): Promise<Auth> {
  if (cachedAuth && cachedProjectId === config.project_id) {
    return cachedAuth;
  }

  let app: FirebaseApp;
  const existing = getApps().find((item) => item.name === "pdd-web");
  if (existing) {
    app = existing;
  } else {
    app = initializeApp(
      {
        apiKey: config.api_key,
        authDomain: config.auth_domain,
        projectId: config.project_id,
        appId: config.app_id,
      },
      "pdd-web"
    );
  }

  const auth = getAuth(app);
  // Session persistence keeps sign-in within the current tab without writing to localStorage.
  await setPersistence(auth, browserSessionPersistence);
  cachedAuth = auth;
  cachedProjectId = config.project_id;
  return auth;
}

export function createFirebaseClient(config: FirebasePublicConfig): FirebaseClient {
  return {
    async signInWithToken(customToken: string): Promise<string> {
      const auth = await getFirebaseAuth(config);
      const credential = await signInWithCustomToken(auth, customToken);
      return credential.user.getIdToken(true);
    },
    subscribeIdToken(callback: (idToken: string | null) => void): () => void {
      let active = true;
      let unsubscribe: (() => void) | null = null;
      void getFirebaseAuth(config)
        .then((auth) => {
          if (!active) return;
          unsubscribe = onIdTokenChanged(auth, async (fbUser) => {
            if (!active) return;
            if (!fbUser) {
              callback(null);
              return;
            }
            try {
              const token = await fbUser.getIdToken();
              if (active) callback(token);
            } catch {
              if (active) callback(null);
            }
          });
        })
        .catch(() => {
          if (active) callback(null);
        });
      return () => {
        active = false;
        unsubscribe?.();
      };
    },
    async signOut(): Promise<void> {
      const auth = await getFirebaseAuth(config);
      await firebaseSignOut(auth);
    },
  };
}
