-- Cabinet items keep their usage status and are removed without deleting the row.
ALTER TABLE msa.medication_cabinet_items
 ADD COLUMN use_status text NOT NULL DEFAULT 'UNKNOWN' CONSTRAINT cabinet_use_status CHECK(use_status IN ('CURRENT','DISCONTINUED','UNKNOWN')),
 ADD COLUMN removed_at timestamptz;

CREATE FUNCTION msa.cabinet_removed_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'Removed cabinet item cannot change';
END $$;
CREATE TRIGGER cabinet_removed BEFORE UPDATE ON msa.medication_cabinet_items FOR EACH ROW
 WHEN (OLD.removed_at IS NOT NULL) EXECUTE FUNCTION msa.cabinet_removed_guard();
