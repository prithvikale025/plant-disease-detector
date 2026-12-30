import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  fetchCurrentUser,
  fetchPublicConfig,
  logoutSession,
  submitConsent,
  verifyOtp,
  type SubmitConsentInput,
  type VerifyOtpInput,
} from "../api";
import type { PublicConfig, UserSummary } from "../types";
import { createFirebaseClient, type FirebaseClient } from "./firebaseClient";

interface AuthContextValue {
  config: PublicConfig | null;
  configError: string | null;
  loading: boolean;
  accessToken: string | null;
  user: UserSummary | null;
  reloadConfig: () => Promise<void>;
  completeOtpVerification: (input: VerifyOtpInput) => Promise<UserSummary>;
  acceptConsent: (input: SubmitConsentInput) => Promise<UserSummary>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({
  children,
  firebaseClientOverride,
}: {
  children: ReactNode;
  firebaseClientOverride?: FirebaseClient;
}) {
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // Firebase ID token lives strictly in React memory.
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserSummary | null>(null);
  const firebaseClientRef = useRef<FirebaseClient | null>(firebaseClientOverride ?? null);

  const reloadConfig = useCallback(async () => {
    try {
      const nextConfig = await fetchPublicConfig();
      setConfig(nextConfig);
      setConfigError(null);
    } catch (error) {
      setConfigError(
        error instanceof Error
          ? error.message
          : "Unable to load app configuration from the server."
      );
    }
  }, []);

  useEffect(() => {
    let active = true;
    let unsubscribe: (() => void) | null = null;

    async function bootstrap() {
      try {
        const nextConfig = await fetchPublicConfig();
        if (!active) return;
        setConfig(nextConfig);
        setConfigError(null);

        if (nextConfig.auth_configured) {
          const client =
            firebaseClientOverride ??
            (nextConfig.firebase_config
              ? createFirebaseClient(nextConfig.firebase_config)
              : null);
          firebaseClientRef.current = client;

          if (client) {
            let initialResolved = false;
            unsubscribe = client.subscribeIdToken((token) => {
              if (!active) return;
              if (!token) {
                setAccessToken(null);
                setUser(null);
                if (!initialResolved) {
                  initialResolved = true;
                  setLoading(false);
                }
                return;
              }
              setAccessToken(token);
              void fetchCurrentUser(token)
                .then((me) => {
                  if (active) setUser(me);
                })
                .catch(() => {
                  if (active) {
                    setAccessToken(null);
                    setUser(null);
                  }
                })
                .finally(() => {
                  if (active && !initialResolved) {
                    initialResolved = true;
                    setLoading(false);
                  }
                });
            });
            return;
          }
        }
      } catch (error) {
        if (!active) return;
        setConfigError(
          error instanceof Error
            ? error.message
            : "Unable to reach the backend server."
        );
      }
      if (active) {
        setLoading(false);
      }
    }

    void bootstrap();
    return () => {
      active = false;
      unsubscribe?.();
    };
  }, [firebaseClientOverride]);

  const completeOtpVerification = useCallback(
    async (input: VerifyOtpInput): Promise<UserSummary> => {
      const response = await verifyOtp(input);
      const client = firebaseClientRef.current;
      if (!client) {
        throw new Error("Firebase client is not initialized.");
      }
      const idToken = await client.signInWithToken(response.custom_token);
      setAccessToken(idToken);
      setUser(response.user);
      return response.user;
    },
    []
  );

  const acceptConsent = useCallback(
    async (input: SubmitConsentInput): Promise<UserSummary> => {
      if (!accessToken) {
        throw new Error("Please sign in before accepting legal terms.");
      }
      const updatedUser = await submitConsent(accessToken, input);
      setUser(updatedUser);
      return updatedUser;
    },
    [accessToken]
  );

  const signOut = useCallback(async () => {
    const currentToken = accessToken;
    setAccessToken(null);
    setUser(null);
    try {
      await logoutSession(currentToken);
    } catch {
      // Proceed to client sign-out even if server revocation fails.
    }
    try {
      await firebaseClientRef.current?.signOut();
    } catch {
      // Already cleared locally.
    }
  }, [accessToken]);

  const value = useMemo<AuthContextValue>(
    () => ({
      config,
      configError,
      loading,
      accessToken,
      user,
      reloadConfig,
      completeOtpVerification,
      acceptConsent,
      signOut,
    }),
    [
      config,
      configError,
      loading,
      accessToken,
      user,
      reloadConfig,
      completeOtpVerification,
      acceptConsent,
      signOut,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
