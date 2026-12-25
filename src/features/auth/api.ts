import { apiJson } from "@/lib/api/client";
import { ENDPOINTS } from "@/lib/api/config";
import type { AuthResponse, User } from "@/types";

export interface LoginInput {
  email: string;
  password: string;
}

export interface SignupInput extends LoginInput {
  fullName: string;
  phone?: string;
  address?: string;
  city?: string;
}

export const authApi = {
  login: (input: LoginInput) =>
    apiJson<AuthResponse>(ENDPOINTS.auth.login, { method: "POST", body: input, token: null }),

  signup: (input: SignupInput) =>
    apiJson<AuthResponse>(ENDPOINTS.auth.signup, { method: "POST", body: input, token: null }),

  me: () => apiJson<User>(ENDPOINTS.auth.me),

  forgotPassword: (email: string) =>
    apiJson<{ message: string }>(ENDPOINTS.auth.forgotPassword, {
      method: "POST",
      body: { email },
      token: null,
    }),

  updateProfile: (input: Partial<User>) =>
    apiJson<User>(ENDPOINTS.auth.me, { method: "PATCH", body: input }),
};
