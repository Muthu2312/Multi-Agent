import { create } from "zustand";
import { createJSONStorage, persist, type StateStorage } from "zustand/middleware";
import type { AuthResponse, TokenBundle, UserProfile } from "@/types/platform";

const safeStorage: StateStorage = {
  getItem: (name) => {
    if (typeof window === "undefined" || typeof window.localStorage?.getItem !== "function") {
      return null;
    }
    return window.localStorage.getItem(name);
  },
  setItem: (name, value) => {
    if (typeof window !== "undefined" && typeof window.localStorage?.setItem === "function") {
      window.localStorage.setItem(name, value);
    }
  },
  removeItem: (name) => {
    if (typeof window !== "undefined" && typeof window.localStorage?.removeItem === "function") {
      window.localStorage.removeItem(name);
    }
  },
};

interface AuthState {
  tokens: TokenBundle | null;
  user: UserProfile | null;
  setAuth: (auth: AuthResponse) => void;
  setUser: (user: UserProfile) => void;
  clearAuth: () => void;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      tokens: null,
      user: null,
      setAuth: (auth) => set({ tokens: auth.tokens, user: auth.user }),
      setUser: (user) => set({ user }),
      clearAuth: () => set({ tokens: null, user: null }),
    }),
    {
      name: "maf-auth-store",
      storage: createJSONStorage(() => safeStorage),
    }
  )
);
