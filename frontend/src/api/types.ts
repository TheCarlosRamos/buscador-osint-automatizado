export type TransportMode = 'mock' | 'real';

export interface HealthApiResponse {
  service: string;
  status: 'ok' | 'degraded' | 'error';
  timestamp: string;
  version?: string;
}

export interface HealthSnapshot extends HealthApiResponse {
  transportMode: TransportMode;
  source: TransportMode;
  description: string;
}

export type UserRole = 'INVESTIGATOR' | 'SUPERVISOR' | 'ADMINISTRATOR';

export interface LoginRequest {
  email: string;
  password: string;
}

export interface TokenPair {
  accessToken: string;
  refreshToken: string;
  tokenType: 'bearer';
  expiresIn: number;
}

export interface AuthenticatedUser {
  id: number;
  email: string;
  name: string;
  role: UserRole;
}

export interface AdminResetPasswordRequest {
  targetUserId: number;
  newPassword: string;
  adminPasswordConfirmation: string;
}

export interface TokenPairApiResponse {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface AuthenticatedUserApiResponse {
  id: number;
  email: string;
  name: string;
  role: UserRole;
}
