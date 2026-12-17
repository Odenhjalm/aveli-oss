do $cancelled_time$
declare
 resv text := pg_get_functiondef('app.dpp_guard_reservation()'::regprocedure);
 prior constant text := $p$       and not exists(select from app.dpp_booking_adjustment a where a.booking_id=b.id and a.event_kind='refund'))
  then raise exception 'dpp_reservation_time_already_booked';end if;$p$;
 revised constant text := $p$       and not exists(select from app.dpp_booking_adjustment a where a.booking_id=b.id and a.event_kind='refund')
       and not exists(select from app.dpp_refund_requests q where q.booking_id=b.id))
  then raise exception 'dpp_reservation_time_already_booked';end if;$p$;
begin
 if length(resv)-length(replace(resv,prior,''))<>length(prior) then
  raise exception 'unexpected reservation guard predecessor';
 end if;
 execute replace(resv,prior,revised);
end;
$cancelled_time$;
