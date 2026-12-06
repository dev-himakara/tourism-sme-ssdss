-- Apply once to the pipeline database. Existing rows are left unassigned.
BEGIN;

ALTER TABLE public.sme_businesses
    ADD COLUMN IF NOT EXISTS pipeline_run_id text REFERENCES public.pipeline_runs (pipeline_run_id);
ALTER TABLE public.ds_poi_attractions
    ADD COLUMN IF NOT EXISTS pipeline_run_id text REFERENCES public.pipeline_runs (pipeline_run_id);

CREATE TABLE public.dss_published_batches (
    ds_id text PRIMARY KEY REFERENCES public.admin_ds_divisions (ds_id),
    pipeline_run_id text NOT NULL REFERENCES public.pipeline_runs (pipeline_run_id),
    published_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    gn_rows bigint NOT NULL CHECK (gn_rows > 0),
    business_rows bigint NOT NULL CHECK (business_rows >= 0),
    category_rows bigint NOT NULL CHECK (category_rows >= 0),
    poi_rows bigint NOT NULL CHECK (poi_rows >= 0),
    intersection_rows bigint NOT NULL CHECK (intersection_rows >= 0)
);
ALTER TABLE public.dss_published_batches ENABLE ROW LEVEL SECURITY;

-- Call after replacing the current rows and links, inside the same transaction.
CREATE FUNCTION public.publish_dss_batch(target_ds text, target_run text)
RETURNS void
LANGUAGE plpgsql
AS $function$
DECLARE
    gn_count bigint;
    business_count bigint;
    poi_count bigint;
    wrong_run bigint;
BEGIN
    SELECT count(*), count(*) FILTER (WHERE pipeline_run_id IS DISTINCT FROM target_run)
    INTO gn_count, wrong_run FROM public.gn_division_master WHERE ds_id = target_ds;
    IF gn_count = 0 OR wrong_run > 0 THEN
        RAISE EXCEPTION 'GN master is empty or contains rows outside the published run';
    END IF;

    SELECT count(*), count(*) FILTER (WHERE pipeline_run_id IS DISTINCT FROM target_run)
    INTO business_count, wrong_run FROM public.sme_businesses WHERE ds_id = target_ds;
    IF wrong_run > 0 THEN
        RAISE EXCEPTION 'Business evidence contains rows outside the published run';
    END IF;

    SELECT count(*), count(*) FILTER (WHERE pipeline_run_id IS DISTINCT FROM target_run)
    INTO poi_count, wrong_run FROM public.ds_poi_attractions WHERE ds_id = target_ds;
    IF wrong_run > 0 THEN
        RAISE EXCEPTION 'POI evidence contains rows outside the published run';
    END IF;

    INSERT INTO public.dss_published_batches
        (ds_id, pipeline_run_id, gn_rows, business_rows, category_rows, poi_rows, intersection_rows)
    VALUES (target_ds, target_run, gn_count, business_count,
        (SELECT count(*) FROM public.sme_business_categories c
         JOIN public.sme_businesses b ON b.business_id = c.business_id
         WHERE b.ds_id = target_ds),
        poi_count,
        (SELECT count(*) FROM public.poi_gn_intersections i
         JOIN public.ds_poi_attractions p ON p.osm_uid = i.osm_uid
         WHERE p.ds_id = target_ds)
    )
    ON CONFLICT (ds_id) DO UPDATE
    SET pipeline_run_id = EXCLUDED.pipeline_run_id,
        published_at = EXCLUDED.published_at,
        gn_rows = EXCLUDED.gn_rows,
        business_rows = EXCLUDED.business_rows,
        category_rows = EXCLUDED.category_rows,
        poi_rows = EXCLUDED.poi_rows,
        intersection_rows = EXCLUDED.intersection_rows;
END;
$function$;

REVOKE EXECUTE ON FUNCTION public.publish_dss_batch(text, text) FROM PUBLIC;

COMMIT;
