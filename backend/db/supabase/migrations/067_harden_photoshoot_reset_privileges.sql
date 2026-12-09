-- The reset helper is SECURITY DEFINER and is called by the service-role
-- client. Browser roles must not be able to invoke it directly.
BEGIN;

REVOKE EXECUTE ON FUNCTION public.reset_daily_photoshoot_if_needed(UUID, DATE)
    FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.reset_daily_photoshoot_if_needed(UUID, DATE)
    TO service_role;

COMMIT;
