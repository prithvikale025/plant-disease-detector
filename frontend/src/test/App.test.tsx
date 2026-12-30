import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "../auth/AuthContext";
import type { FirebaseClient } from "../auth/firebaseClient";
import { AppRoutes } from "../App";
import type { PublicConfig } from "../types";

function makeConfig(overrides: Partial<PublicConfig> = {}): PublicConfig {
  return {
    auth_configured: true,
    firebase_config: {
      api_key: "test-api-key",
      auth_domain: "plant-test.firebaseapp.com",
      project_id: "plant-test",
      app_id: "1:123:web:abc",
    },
    model_ready: true,
    model_message: "Model ready.",
    model_info: {
      architecture: "mobilenet_v3_small",
      model_version: "mv3s-test",
      num_classes: 3,
      trained_at: "2026-12-29T00:00:00+00:00",
      supported_classes: [
        { class_name: "Tomato___Early_blight", label: "Tomato — Early blight", plant: "Tomato" },
        { class_name: "Tomato___Late_blight", label: "Tomato — Late blight", plant: "Tomato" },
        { class_name: "Tomato___Healthy", label: "Tomato — Healthy", plant: "Tomato" },
      ],
      supported_plants: [{ name: "Tomato", class_count: 3 }],
    },
    terms_version: "2026-12-29-draft-v1",
    privacy_version: "2026-12-29-draft-v1",
    otp_expiry_seconds: 600,
    otp_resend_seconds: 60,
    max_upload_bytes: 5 * 1024 * 1024,
    accepted_mime_types: ["image/jpeg", "image/png"],
    ...overrides,
  };
}

function makeMockFirebaseClient(initialToken: string | null = null): FirebaseClient {
  return {
    signInWithToken: vi.fn(async () => "fb-id-token-test"),
    subscribeIdToken: vi.fn((callback) => {
      callback(initialToken);
      return () => undefined;
    }),
    signOut: vi.fn(async () => undefined),
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderAt(initialRoute: string, fbClient?: FirebaseClient) {
  return render(
    <AuthProvider firebaseClientOverride={fbClient ?? makeMockFirebaseClient()}>
      <MemoryRouter initialEntries={[initialRoute]}>
        <AppRoutes />
      </MemoryRouter>
    </AuthProvider>
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function stubObjectUrls() {
  if (!("createObjectURL" in URL)) {
    Object.defineProperty(URL, "createObjectURL", {
      value: vi.fn(() => "blob:preview-url"),
      configurable: true,
      writable: true,
    });
  } else {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:preview-url");
  }
  if (!("revokeObjectURL" in URL)) {
    Object.defineProperty(URL, "revokeObjectURL", {
      value: vi.fn(),
      configurable: true,
      writable: true,
    });
  } else {
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
  }
}

describe("Plant Disease Detector UI", () => {
  it("renders landing page with Scan a plant action", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input) === "/api/v1/config") return jsonResponse(makeConfig());
        return jsonResponse({}, 404);
      })
    );

    renderAt("/");
    expect(
      await screen.findByRole("heading", { name: /check a leaf photo/i })
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /scan a plant/i })).toHaveAttribute(
      "href",
      "/auth?mode=signup"
    );
  });

  it("shows auth setup instructions when Firebase/Resend are unconfigured", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(makeConfig({ auth_configured: false, firebase_config: null }))
      )
    );

    renderAt("/auth?mode=signup");
    expect(await screen.findByText(/authentication setup required/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /send signup code/i })).toBeDisabled();
  });

  it("enforces consent during signup, completes OTP + Firebase custom token flow, and shows predictions", async () => {
    const user = userEvent.setup();
    const mockFb = makeMockFirebaseClient(null);

    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/v1/config") return jsonResponse(makeConfig());
      if (url === "/api/v1/auth/otp/request") {
        return jsonResponse({
          status: "sent",
          message: "We sent a 6-digit verification code to your email address.",
          expires_in: 600,
          resend_after: 60,
        });
      }
      if (url === "/api/v1/auth/otp/verify") {
        return jsonResponse({
          custom_token: "fb-custom-token-abc",
          user: {
            id: "u-1",
            email: "grower@example.org",
            consent_current: true,
            required_terms_version: "2026-12-29-draft-v1",
            required_privacy_version: "2026-12-29-draft-v1",
            latest_acceptance: {
              terms_version: "2026-12-29-draft-v1",
              privacy_version: "2026-12-29-draft-v1",
              accepted_at: "2026-12-29T12:00:00Z",
              acceptance_source: "signup_otp",
            },
          },
        });
      }
      if (url === "/api/v1/predict") {
        return jsonResponse({
          predicted_class: "Tomato___Early_blight",
          predicted_label: "Tomato — Early blight",
          confidence: 0.82,
          top_predictions: [
            {
              class_name: "Tomato___Early_blight",
              label: "Tomato — Early blight",
              confidence: 0.82,
            },
            {
              class_name: "Tomato___Late_blight",
              label: "Tomato — Late blight",
              confidence: 0.12,
            },
            {
              class_name: "Tomato___Healthy",
              label: "Tomato — Healthy",
              confidence: 0.06,
            },
          ],
          model_version: "mv3s-test",
          disclaimer:
            "Results are statistical estimates for classes present in the model's training data.",
          image_metadata: { format: "PNG", width: 128, height: 128 },
        });
      }
      return jsonResponse({}, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    stubObjectUrls();

    renderAt("/auth?mode=signup", mockFb);

    const emailInput = await screen.findByLabelText(/email address/i);
    await waitFor(() => expect(emailInput).toBeEnabled());

    const submitBtn = screen.getByRole("button", { name: /send signup code/i });
    expect(submitBtn).toBeDisabled();

    await user.type(emailInput, "grower@example.org");
    const checkboxes = screen.getAllByRole("checkbox");
    await user.click(checkboxes[0]);
    await user.click(checkboxes[1]);
    expect(submitBtn).toBeEnabled();

    await user.click(submitBtn);
    const otpInput = await screen.findByLabelText(/one-time passcode/i);
    expect(screen.getByText(/code expires in/i)).toBeInTheDocument();

    await user.type(otpInput, "123456");
    await user.click(screen.getByRole("button", { name: /verify and continue/i }));

    expect(mockFb.signInWithToken).toHaveBeenCalledWith("fb-custom-token-abc");
    expect(await screen.findByRole("heading", { name: /scan a plant leaf/i })).toBeInTheDocument();

    const file = new File([new Uint8Array([137, 80, 78, 71])], "leaf.png", {
      type: "image/png",
    });
    const fileInput = document.getElementById("plant-file-input") as HTMLInputElement;
    await user.upload(fileInput, file);

    await user.click(await screen.findByRole("button", { name: /analyze photo/i }));
    expect(
      await screen.findByRole("heading", { name: /tomato — early blight/i })
    ).toBeInTheDocument();
    expect(screen.getByText(/top 3 predictions/i)).toBeInTheDocument();
    expect(screen.getAllByText(/82\.0%/)).toHaveLength(2);
    expect(screen.getByText(/12\.0%/)).toBeInTheDocument();
    expect(screen.getByText(/6\.0%/)).toBeInTheDocument();
    expect(screen.getByText(/supported classes \(3\)/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/plant type \(optional\)/i)).toBeInTheDocument();
  });

  it("disables prediction when model is unavailable", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/api/v1/config") {
          return jsonResponse(
            makeConfig({
              model_ready: false,
              model_info: null,
              model_message: "No trained model is installed yet.",
            })
          );
        }
        if (url === "/api/v1/account/me") {
          return jsonResponse({
            id: "u-1",
            email: "grower@example.org",
            consent_current: true,
            required_terms_version: "2026-12-29-draft-v1",
            required_privacy_version: "2026-12-29-draft-v1",
            latest_acceptance: null,
          });
        }
        return jsonResponse({}, 404);
      })
    );
    stubObjectUrls();

    renderAt("/scan", makeMockFirebaseClient("fb-id-token-existing"));
    expect(
      await screen.findByText(/prediction disabled until a model is trained/i)
    ).toBeInTheDocument();

    const file = new File([new Uint8Array([137, 80, 78, 71])], "leaf.png", {
      type: "image/png",
    });
    await user.upload(document.getElementById("plant-file-input") as HTMLInputElement, file);
    expect(screen.getByRole("button", { name: /analyze photo/i })).toBeDisabled();
  });

  it("labels Terms and Privacy pages clearly as drafts", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse(makeConfig()))
    );

    renderAt("/terms");
    expect(await screen.findByText(/draft for legal review/i)).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /terms and conditions \(draft\)/i })
    ).toBeInTheDocument();
  });
});
