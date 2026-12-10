import { z } from "zod";

export const loginSchema = z.object({
  email: z.string().trim().email("Enter a valid work email address"),
  password: z.string().min(1, "Password is required"),
});

export const registerSchema = z.object({
  fullName: z.string().trim().min(2, "Full name must be at least 2 characters"),
  email: z.string().trim().email("Enter a valid work email address"),
  password: z
    .string()
    .min(10, "Password must be at least 10 characters")
    .refine((val) => val.trim().length > 0, "Password must not be whitespace-only"),
  organizationName: z.string().trim().min(2, "Organization name must be at least 2 characters"),
});

export type LoginValues = z.infer<typeof loginSchema>;
export type RegisterValues = z.infer<typeof registerSchema>;
