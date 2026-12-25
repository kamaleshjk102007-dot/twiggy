"use client";

import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { AlertCircle } from "lucide-react";
import { profileSchema, type ProfileValues } from "@/schemas/profile";
import { authApi } from "@/features/auth/api";
import { useAuthStore } from "@/stores/auth-store";
import { toast } from "@/stores/toast-store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label, FieldError } from "@/components/ui/label";
import type { User } from "@/types";

export function ProfileForm({ user }: { user: User }) {
  const setUser = useAuthStore((s) => s.setUser);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<ProfileValues>({
    resolver: zodResolver(profileSchema),
    defaultValues: {
      fullName: user.fullName,
      phone: user.phone,
      address: user.address,
      city: user.city,
      dietaryPreference: user.dietaryPreference,
      allergens: user.allergens,
      otherAllergen: user.otherAllergen ?? "",
      defaultBudget: user.defaultBudget,
    },
  });

  async function onSubmit(values: ProfileValues) {
    try {
      // Only personal details are sent from this form; preferences are saved in their own form.
      const updated = await authApi.updateProfile({
        fullName: values.fullName,
        phone: values.phone,
        address: values.address,
        city: values.city,
      });
      setUser(updated);
      toast.success("Profile updated");
    } catch (err) {
      toast.error("Could not save profile", err instanceof Error ? err.message : undefined);
    }
  }

  return (
    <form onSubmit={handleSubmit(onSubmit)} noValidate className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="fullName">Full name</Label>
          <Input id="fullName" autoComplete="name" aria-invalid={!!errors.fullName} {...register("fullName")} />
          <FieldError message={errors.fullName?.message} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="phone">Mobile number</Label>
          <Input id="phone" type="tel" inputMode="numeric" autoComplete="tel" aria-invalid={!!errors.phone} {...register("phone")} />
          <FieldError message={errors.phone?.message} />
        </div>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="address">Delivery address</Label>
        <Input id="address" autoComplete="street-address" aria-invalid={!!errors.address} {...register("address")} />
        <FieldError message={errors.address?.message} />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="city">City</Label>
          <Input id="city" autoComplete="address-level2" aria-invalid={!!errors.city} {...register("city")} />
          <FieldError message={errors.city?.message} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="email">Email</Label>
          <Input id="email" type="email" value={user.email} disabled readOnly />
          <p className="text-xs text-muted-foreground">Email is used to sign in and cannot be changed here.</p>
        </div>
      </div>
      <div className="flex items-center gap-3">
        <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
          Save details
        </Button>
        {!isDirty && !isSubmitting && (
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <AlertCircle className="h-3.5 w-3.5" aria-hidden /> No unsaved changes
          </span>
        )}
      </div>
    </form>
  );
}
