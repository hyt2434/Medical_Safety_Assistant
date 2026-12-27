-- Tickets get their own guard. The shared guard also asked an assigning admin for the queue permission,
-- and it let a requester or staff member set any status.
CREATE FUNCTION msa.support_ticket_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE actor uuid:=msa.actor_id(); staff boolean;
BEGIN
 IF actor IS NULL THEN RAISE EXCEPTION 'Authenticated actor required'; END IF;
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Domain history cannot be deleted'; END IF;
 IF TG_OP='INSERT' THEN
  IF NEW.requester_user_id<>actor THEN RAISE EXCEPTION 'Ticket requester mismatch'; END IF;
  IF NEW.assigned_support_user_id IS NOT NULL OR NEW.status<>'OPEN' THEN RAISE EXCEPTION 'Assignment requires separate staff action'; END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW)-ARRAY['assigned_support_user_id','status','updated_at'])<>(to_jsonb(OLD)-ARRAY['assigned_support_user_id','status','updated_at'])
  THEN RAISE EXCEPTION 'Immutable ticket source'; END IF;
 IF OLD.status='CLOSED' THEN RAISE EXCEPTION 'Closed ticket cannot change'; END IF;
 IF NEW.assigned_support_user_id IS DISTINCT FROM OLD.assigned_support_user_id THEN
  IF NOT msa.has_server_permission('operations.assign') THEN RAISE EXCEPTION 'Ticket assignment denied'; END IF;
  IF NEW.assigned_support_user_id IS NULL OR NEW.assigned_support_user_id=OLD.requester_user_id
   THEN RAISE EXCEPTION 'Ticket needs another person as assignee'; END IF;
 END IF;
 IF NEW.status<>OLD.status THEN
  staff:=coalesce(actor=OLD.assigned_support_user_id,false) AND msa.has_server_permission('operations.queue');
  IF NOT ((staff AND NEW.status IN ('IN_PROGRESS','AWAITING_USER','RESOLVED'))
   OR (actor=OLD.requester_user_id AND (NEW.status='CLOSED'
    OR (NEW.status='IN_PROGRESS' AND OLD.status IN ('AWAITING_USER','RESOLVED')))))
   THEN RAISE EXCEPTION 'Ticket status change denied'; END IF;
 END IF;
 NEW.updated_at:=clock_timestamp();
 RETURN NEW;
END $$;
DROP TRIGGER domain_guard ON msa.support_tickets;
CREATE TRIGGER domain_guard BEFORE INSERT OR UPDATE OR DELETE ON msa.support_tickets
 FOR EACH ROW EXECUTE FUNCTION msa.support_ticket_guard();

CREATE FUNCTION msa.support_message_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT FROM msa.support_tickets WHERE id=NEW.ticket_id AND status='CLOSED')
  THEN RAISE EXCEPTION 'Closed ticket accepts no message'; END IF;
 RETURN NEW;
END $$;
-- Runs after domain_guard, which locks the ticket and checks the author.
CREATE TRIGGER ticket_open BEFORE INSERT ON msa.support_messages FOR EACH ROW EXECUTE FUNCTION msa.support_message_guard();
