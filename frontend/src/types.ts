export interface SupportedClassInfo {
  class_name: string;
  label: string;
  plant?: string | null;
}

export interface SupportedPlantInfo {
  name: string;
  class_count: number;
}

export interface ModelPublicInfo {
  architecture: string | null;
  model_version: string | null;
  num_classes: number | null;
  trained_at: string | null;
  supported_classes?: SupportedClassInfo[];
  supported_plants?: SupportedPlantInfo[];
}

export interface FirebasePublicConfig {
  api_key: string;
  auth_domain: string;
  project_id: string;
  app_id: string;
}

export interface PublicConfig {
  auth_configured: boolean;
  firebase_config: FirebasePublicConfig | null;
  model_ready: boolean;
  model_message: string;
  model_info: ModelPublicInfo | null;
  terms_version: string;
  privacy_version: string;
  otp_expiry_seconds: number;
  otp_resend_seconds: number;
  max_upload_bytes: number;
  accepted_mime_types: string[];
}

export interface LegalAcceptanceInfo {
  terms_version: string;
  privacy_version: string;
  accepted_at: string;
  acceptance_source: string;
}

export interface UserSummary {
  id: string;
  email: string;
  consent_current: boolean;
  required_terms_version: string;
  required_privacy_version: string;
  latest_acceptance: LegalAcceptanceInfo | null;
}

export interface OtpVerifyResponse {
  custom_token: string;
  user: UserSummary;
}

export interface OtpRequestResponse {
  status: "sent";
  message: string;
  expires_in: number;
  resend_after: number;
}

export interface PredictionItem {
  class_name: string;
  label: string;
  confidence: number;
}

export interface PredictResponse {
  predicted_class: string;
  predicted_label: string;
  confidence: number;
  top_predictions: PredictionItem[];
  plant_filter?: string | null;
  model_version: string | null;
  disclaimer: string;
  image_metadata: {
    format: string;
    width: number;
    height: number;
  };
}
