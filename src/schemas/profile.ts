import { z } from "zod";

export const dietaryValues = ["vegetarian", "non-vegetarian", "jain", "eggetarian"] as const;
export const allergenValues = ["peanuts", "dairy", "gluten", "soy", "shellfish", "egg", "tree nuts", "other"] as const;

export const profileSchema = z.object({
  fullName: z.string().trim().min(2, "Enter your full name").max(80),
  phone: z
    .string()
    .trim()
    .regex(/^[6-9]\d{9}$/, "Enter a valid 10-digit mobile number"),
  address: z.string().trim().min(5, "Enter your delivery address"),
  city: z.string().trim().min(2, "Enter your city"),
  dietaryPreference: z.enum(dietaryValues),
  allergens: z.array(z.enum(allergenValues)),
  otherAllergen: z.string().trim().max(120).optional(),
  defaultBudget: z.coerce
    .number({ invalid_type_error: "Enter a budget" })
    .min(50, "Minimum budget is ₹50")
    .max(10000, "Maximum budget is ₹10,000"),
});

export type ProfileValues = z.infer<typeof profileSchema>;
