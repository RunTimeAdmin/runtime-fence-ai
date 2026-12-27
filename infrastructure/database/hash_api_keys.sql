-- Replaces API keys saved by older versions with their SHA-256 hash.
-- Update the API first: older versions can't check a hashed key.
-- The keys keep working. Running this again changes nothing. It can't be undone.

UPDATE users
SET api_key = encode(sha256(convert_to(api_key, 'UTF8')), 'hex')
WHERE starts_with(api_key, 'ks_');
