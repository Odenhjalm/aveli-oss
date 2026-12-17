import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:url_launcher/url_launcher.dart';

import '../data/teacher_session_repository.dart';
import 'company_session_entry.dart' show sessionClock, sessionSwedishTime;

typedef PerformerDetailsLoader =
    Future<CompanySessionPerformerDetails> Function(String orderId);

String _buyerName(String? value) =>
    value == null || value.trim().isEmpty ? 'Kundens namn saknas' : value;

const _statuses = {
  'confirmed': 'Bokad',
  'fulfilled': 'Genomförd',
  'review': 'Betalningen kontrolleras',
  'cancelled': 'Avbokad',
  'expired': 'Reservationen har upphört',
  'reserved': 'Reserverad – väntar på betalning',
};

class _BookingSummary extends StatelessWidget {
  const _BookingSummary({required this.booking, this.buyerName});
  final Map<String, dynamic> booking;
  final String? buyerName;

  @override
  Widget build(BuildContext context) {
    final offer = (booking['offer'] as Map).cast<String, dynamic>();
    final start = DateTime.parse(offer['starts_at'] as String);
    final duration = offer['duration_minutes'] as int;
    final end =
        DateTime.tryParse(offer['ends_at'] as String? ?? '') ??
        start.add(Duration(minutes: duration));
    final date = DateFormat(
      'EEEE d MMMM yyyy',
      'sv',
    ).format(sessionSwedishTime(start));
    final from = sessionClock(start);
    var until = sessionClock(end);
    if (!DateUtils.isSameDay(
      sessionSwedishTime(start),
      sessionSwedishTime(end),
    )) {
      final endDay = DateFormat('d MMMM', 'sv').format(sessionSwedishTime(end));
      until = '$until ($endDay)';
    }
    final theme = Theme.of(context).textTheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          _buyerName(buyerName ?? booking['buyer_display_name'] as String?),
          style: theme.titleLarge,
        ),
        const SizedBox(height: 8),
        Text(date, style: theme.titleMedium),
        Text('Kl. $from–$until · svensk tid · $duration min'),
        const SizedBox(height: 6),
        Text(offer['title'] as String, style: theme.bodyLarge),
        const SizedBox(height: 6),
        Text(
          _statuses[booking['state']] ?? 'Status behöver kontrolleras',
          style: theme.labelLarge,
        ),
      ],
    );
  }
}

class CompanySessionProviderBookings extends StatelessWidget {
  const CompanySessionProviderBookings({
    super.key,
    required this.bookings,
    required this.onOpen,
    this.busy = false,
  });

  final List<Map<String, dynamic>> bookings;
  final ValueChanged<Map<String, dynamic>> onOpen;
  final bool busy;

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    mainAxisSize: MainAxisSize.min,
    children: [
      Semantics(
        header: true,
        child: Text(
          'Mina kundbokningar',
          style: Theme.of(context).textTheme.headlineSmall,
        ),
      ),
      const SizedBox(height: 8),
      if (bookings.isEmpty)
        const Padding(
          padding: EdgeInsets.only(bottom: 16),
          child: Text('Du har inga kundbokningar just nu.'),
        ),
      for (final booking in bookings)
        Card(
          key: ValueKey('provider-booking-${booking["order_id"]}'),
          margin: const EdgeInsets.only(bottom: 12),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              mainAxisSize: MainAxisSize.min,
              children: [
                _BookingSummary(booking: booking),
                const SizedBox(height: 8),
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    onPressed: busy ? null : () => onOpen(booking),
                    icon: const Icon(Icons.contact_phone_outlined),
                    label: const Text('Visa kundbokningen'),
                  ),
                ),
              ],
            ),
          ),
        ),
    ],
  );
}

class CompanySessionProviderBookingDetails extends StatefulWidget {
  const CompanySessionProviderBookingDetails({
    super.key,
    required this.booking,
    required this.accountIdentity,
    required this.loadDetails,
    this.launchPhone,
  });

  final Map<String, dynamic> booking;
  final Object accountIdentity;
  final PerformerDetailsLoader loadDetails;
  final Future<bool> Function(Uri)? launchPhone;

  @override
  State<CompanySessionProviderBookingDetails> createState() =>
      _CompanySessionProviderBookingDetailsState();
}

class _CompanySessionProviderBookingDetailsState
    extends State<CompanySessionProviderBookingDetails> {
  CompanySessionPerformerDetails? _details;
  bool _loading = true;
  bool _retry = true;
  bool _calling = false;
  String? _error;
  String? _callError;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(CompanySessionProviderBookingDetails oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.accountIdentity, widget.accountIdentity) ||
        oldWidget.booking['order_id'] != widget.booking['order_id']) {
      _load();
    }
  }

  @override
  void dispose() {
    _generation++;
    super.dispose();
  }

  Future<void> _load() async {
    final generation = ++_generation;
    final orderId = widget.booking['order_id'] as String;
    setState(() {
      _loading = true;
      _details = null;
      _error = null;
      _callError = null;
      _calling = false;
      _retry = true;
    });
    try {
      final details = await widget.loadDetails(orderId);
      if (!mounted || generation != _generation) return;
      if (details.orderId != orderId) {
        throw const FormatException('Performer booking identity mismatch');
      }
      setState(() {
        _details = details;
        _loading = false;
      });
    } catch (error) {
      if (!mounted || generation != _generation) return;
      final denied =
          error is DioException &&
          const {401, 403, 404}.contains(error.response?.statusCode);
      setState(() {
        _loading = false;
        _retry = !denied;
        _error = denied
            ? 'Bokningsuppgifterna är inte tillgängliga för ditt konto.'
            : 'Bokningsuppgifterna kunde inte hämtas. Försök igen.';
      });
    }
  }

  Future<void> _call() async {
    final telephone = _details?.telephone;
    if (_calling || _details?.contactAvailable != true || telephone == null) {
      return;
    }
    final generation = _generation;
    setState(() {
      _calling = true;
      _callError = null;
    });
    var opened = false;
    try {
      final uri = Uri(scheme: 'tel', path: telephone);
      opened =
          await (widget.launchPhone?.call(uri) ??
              launchUrl(uri, mode: LaunchMode.externalApplication));
    } catch (_) {
      opened = false;
    }
    if (!mounted || generation != _generation) return;
    setState(() {
      _calling = false;
      if (!opened) {
        _callError =
            'Telefonappen kunde inte öppnas. Du kan kopiera numret och ringa manuellt.';
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final details = _details;
    final theme = Theme.of(context).textTheme;
    final colors = Theme.of(context).colorScheme;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        _BookingSummary(
          booking: widget.booking,
          buyerName: details?.buyerDisplayName,
        ),
        const Divider(height: 28),
        if (_loading)
          const SizedBox(
            height: 72,
            child: Center(
              child: CircularProgressIndicator(
                semanticsLabel: 'Hämtar bokningsuppgifter',
              ),
            ),
          )
        else if (_error != null) ...[
          Semantics(liveRegion: true, child: Text(_error!)),
          if (_retry)
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: _load,
                icon: const Icon(Icons.refresh),
                label: const Text('Försök igen'),
              ),
            ),
        ] else if (details != null) ...[
          Text('Telefonnummer för bokningen', style: theme.titleMedium),
          const SizedBox(height: 8),
          if (details.contactAvailable && details.telephone != null) ...[
            SelectableText(details.telephone!, style: theme.bodyLarge),
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerLeft,
              child: FilledButton.icon(
                style: FilledButton.styleFrom(
                  backgroundColor: Color.alphaBlend(
                    Colors.black.withValues(alpha: .38),
                    colors.primary,
                  ),
                  foregroundColor: Colors.white,
                ),
                onPressed: _calling ? null : _call,
                icon: const Icon(Icons.call_outlined),
                label: Text(_calling ? 'Öppnar telefonen…' : 'Ring kunden'),
              ),
            ),
            if (_callError != null)
              Semantics(liveRegion: true, child: Text(_callError!)),
          ] else
            const Text(
              'Telefonnumret är inte tillgängligt för den här bokningen.',
            ),
          const Divider(height: 28),
          Text('Inför sessionen', style: theme.titleMedium),
          const SizedBox(height: 8),
          if (details.preparationState ==
              CompanySessionPreparationState.notConfigured)
            const Text(
              'Ingen förberedelsefråga är kopplad till den här bokningen.',
            )
          else if (details.preparationState ==
              CompanySessionPreparationState.unavailable)
            const Text(
              'Fråga och svar är inte tillgängliga för den här bokningen.',
            )
          else ...[
            Text(details.question!, style: theme.bodyLarge),
            const SizedBox(height: 10),
            if (details.preparationState ==
                CompanySessionPreparationState.answered)
              SelectableText(details.answer!)
            else
              const Text('Inget svar har lämnats.'),
          ],
        ],
      ],
    );
  }
}
