/**
 * Client-side validation helpers aligned with backend/validators.py rules.
 */

const EMAIL_REGEX =
  /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$/;

export function validateEmail(email) {
  if (!email || !email.trim()) return "Email address is required.";
  const cleaned = email.trim().toLowerCase();
  const localPart = cleaned.split("@")[0] || "";
  if (
    cleaned.length > 254 ||
    !EMAIL_REGEX.test(cleaned) ||
    localPart.includes("..") ||
    localPart.startsWith(".") ||
    localPart.endsWith(".")
  ) {
    return "Please enter a valid email address.";
  }
  return "";
}

export function validatePasswordStrength(password) {
  if (!password) return "Password is required.";
  const missing = [];
  if (password.length < 8) missing.push("at least 8 characters");
  if (!/[A-Z]/.test(password)) missing.push("one uppercase letter");
  if (!/[a-z]/.test(password)) missing.push("one lowercase letter");
  if (!/[0-9]/.test(password)) missing.push("one digit");
  if (!/[^A-Za-z0-9]/.test(password)) missing.push("one special character");
  return missing.length > 0 ? `Password must include ${missing.join(", ")}.` : "";
}

export function validateRegistrationForm({ full_name, email, password, confirm_password }) {
  const errors = {};
  if (!full_name || full_name.trim().length < 2) {
    errors.full_name = "Full name must be at least 2 characters.";
  }
  const emailErr = validateEmail(email);
  if (emailErr) errors.email = emailErr;
  const pwErr = validatePasswordStrength(password);
  if (pwErr) errors.password = pwErr;
  if (!confirm_password || confirm_password !== password) {
    errors.confirm_password = "Passwords do not match.";
  }
  return errors;
}

export function validateLoginForm({ email, password }) {
  const errors = {};
  const emailErr = validateEmail(email);
  if (emailErr) errors.email = emailErr;
  if (!password) errors.password = "Password is required.";
  return errors;
}

export function validateTravelForm(form) {
  const errors = {};
  if (!form.starting_location || !form.starting_location.trim()) {
    errors.starting_location = "Starting location is required.";
  }
  if (!form.start_date) {
    errors.start_date = "Start date is required.";
  }
  if (!form.end_date) {
    errors.end_date = "End date is required.";
  } else if (form.start_date && form.end_date < form.start_date) {
    errors.end_date = "End date cannot be earlier than start date.";
  } else if (form.start_date && form.end_date) {
    const diffDays =
      Math.round((new Date(form.end_date) - new Date(form.start_date)) / (1000 * 60 * 60 * 24)) + 1;
    if (diffDays > 60) {
      errors.end_date = "Trip duration cannot exceed 60 days.";
    }
  }
  const travelers = Number(form.travelers);
  if (!Number.isInteger(travelers) || travelers < 1 || travelers > 30) {
    errors.travelers = "Travelers must be between 1 and 30.";
  }
  const budget = Number(form.budget);
  if (Number.isNaN(budget) || budget <= 0) {
    errors.budget = "Budget must be greater than 0.";
  }
  if (form.include_vehicle_rental) {
    const rentalDays = Number(form.rental_duration_days || 1);
    if (!Number.isInteger(rentalDays) || rentalDays < 1 || rentalDays > 60) {
      errors.rental_duration_days = "Rental duration must be between 1 and 60 days.";
    }
  }
  return errors;
}
