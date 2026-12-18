import { AbstractControl, ValidationErrors, Validators } from '@angular/forms';

/** Rejects names that are empty or only spaces. */
export const notBlank = Validators.pattern(/\S/);

/** At most two decimals and within the backend's DECIMAL(14,2) range. */
export function money(control: AbstractControl): ValidationErrors | null {
  const value = control.value;
  if (value === null || value === '' || value === undefined) return null;
  const text = String(value);
  if (!/^-?\d+(\.\d{1,2})?$/.test(text)) return { money: true };
  return Math.abs(Number(value)) >= 1e12 ? { money: true } : null;
}

/** Whole number (the browser's number input allows 1.5). */
export const wholeNumber = Validators.pattern(/^\d+$/);
