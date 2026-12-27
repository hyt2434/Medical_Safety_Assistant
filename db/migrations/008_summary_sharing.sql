-- A clinician lists only the grants that are active now. Ended grants stay visible to the patient alone.
CREATE POLICY shared_with_hcp ON msa.summary_shares FOR SELECT USING(
 hcp_id=msa.actor_id() AND msa.has_server_permission('clinical.case_review')
 AND granted_at<=statement_timestamp() AND revoked_at IS NULL
 AND (expires_at IS NULL OR expires_at>statement_timestamp()));

-- Shared sections carry the date of their data; everything else of the summary stays hidden.
CREATE OR REPLACE FUNCTION msa.shared_summary(share_id uuid) RETURNS jsonb LANGUAGE plpgsql STABLE
 SECURITY DEFINER SET search_path=pg_catalog,msa AS $$
DECLARE p msa.summary_shares; doc jsonb;
BEGIN
 IF msa.actor_id() IS NULL THEN RAISE EXCEPTION 'Summary sharing denied: missing authenticated context'; END IF;
 SELECT * INTO STRICT p FROM msa.summary_shares WHERE id=share_id;
 IF msa.actor_id()<>p.user_id AND (msa.actor_id() IS DISTINCT FROM p.hcp_id
  OR NOT msa.can_access_summary(p.summary_id,p.user_id) OR p.revoked_at IS NOT NULL
  OR p.granted_at>statement_timestamp() OR (p.expires_at IS NOT NULL AND p.expires_at<=statement_timestamp()))
  THEN RAISE EXCEPTION 'Summary sharing denied'; END IF;
 SELECT summary_content INTO STRICT doc FROM msa.patient_health_summaries WHERE id=p.summary_id AND user_id=p.user_id;
 IF p.scope='FULL' THEN RETURN doc; END IF;
 RETURN jsonb_build_object('schema','shared-summary.v1','as_of',doc->'as_of','sections',coalesce((
  SELECT jsonb_agg(e) FROM jsonb_array_elements(doc->'sections') e WHERE p.allowed_sections ? (e->>'key')),'[]'::jsonb));
END $$;
