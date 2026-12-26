-- A proposed schedule stands on its own instead of superseding the current one, so the current
-- schedule stays usable while the proposal is reviewed. Only transcriptions stay one per entry.
DROP INDEX msa.one_schedule_root;
CREATE UNIQUE INDEX one_schedule_root ON msa.medication_schedules(entry_version_id)
 WHERE supersedes_schedule_id IS NULL AND schedule_origin='PRESCRIPTION_TRANSCRIPTION';

-- One undecided schedule request per medication. The item lock serializes concurrent requests.
CREATE FUNCTION msa.schedule_request_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE item uuid;
BEGIN
 SELECT e.item_id INTO STRICT item FROM msa.medication_schedules s
  JOIN msa.medication_entry_versions e ON e.id=s.entry_version_id
  WHERE s.id=NEW.schedule_id AND s.user_id=NEW.user_id;
 PERFORM FROM msa.intake_items WHERE id=item FOR UPDATE;
 IF EXISTS(SELECT FROM msa.review_cases c JOIN msa.medication_schedules s ON s.id=c.schedule_id
   JOIN msa.medication_entry_versions e ON e.id=s.entry_version_id
   WHERE e.item_id=item AND c.user_id=NEW.user_id AND c.status NOT IN ('CLOSED','CANCELLED')
    AND NOT EXISTS(SELECT FROM msa.review_outcomes o WHERE o.case_id=c.id))
  THEN RAISE EXCEPTION 'A schedule request for this medication is still waiting for a decision'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER schedule_request_once BEFORE INSERT ON msa.review_cases FOR EACH ROW
 WHEN (NEW.case_type='SCHEDULE') EXECUTE FUNCTION msa.schedule_request_guard();

-- Without the supersede link, a replaced schedule is recognized by the newer verification.
CREATE FUNCTION msa.reminder_replacement_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='UPDATE' THEN
  IF OLD.enabled THEN RETURN NEW; END IF;
 END IF;
 IF EXISTS(SELECT FROM msa.medication_schedules s JOIN msa.medication_entry_versions e ON e.id=s.entry_version_id
   JOIN msa.medication_entry_versions newer_entry ON newer_entry.item_id=e.item_id
   JOIN msa.medication_schedules newer ON newer.entry_version_id=newer_entry.id
   WHERE s.id=NEW.schedule_id AND newer.id<>s.id AND newer.user_id=s.user_id AND newer.verified_at>s.verified_at)
  THEN RAISE EXCEPTION 'Schedule was replaced by a newer verified schedule'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER reminder_replacement BEFORE INSERT OR UPDATE ON msa.reminder_settings FOR EACH ROW
 WHEN (NEW.enabled) EXECUTE FUNCTION msa.reminder_replacement_guard();
