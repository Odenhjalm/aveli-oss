import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/shared/utils/slug_validator.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/offers/data/special_offer_price_quote.dart';
import 'package:aveli/features/offers/presentation/special_offer_price_breakdown.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/navigation/hosted_checkout_redirect.dart';

final educationResultCheckoutRedirectProvider =
    Provider<Future<void> Function(String)>((ref) => redirectToHostedCheckout);

class SpecialOfferResultPage extends ConsumerWidget {
  const SpecialOfferResultPage({
    super.key,
    required this.orderId,
    this.cancelled = false,
  });
  final String orderId;
  final bool cancelled;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final scope = ref.watch(authSessionScopeProvider);
    return _OrderResult(
      key: ValueKey((orderId, cancelled, scope)),
      orderId: orderId,
      cancelled: cancelled,
      scope: scope,
    );
  }
}

class _OrderResult extends ConsumerStatefulWidget {
  const _OrderResult({
    super.key,
    required this.orderId,
    required this.cancelled,
    required this.scope,
  });
  final String orderId;
  final bool cancelled;
  final AuthSessionScope scope;
  @override
  ConsumerState<_OrderResult> createState() => _ResultState();
}

class _ResultState extends ConsumerState<_OrderResult> {
  bool get _current =>
      mounted && ref.read(authSessionScopeProvider) == widget.scope;
  Map<String, dynamic>? _result;
  bool _busy = false;
  String? _error;
  SpecialOfferPriceQuote? _priceQuote;
  List<({String id, String title})> _courses = [];
  String? _courseError;

  @override
  void initState() {
    super.initState();
    Future.microtask(_read);
  }

  Future<void> _read({bool recheck = false, bool refreshLinks = false}) async {
    if (!_current || _busy) return;
    if (recheck && ref.read(appConfigProvider).isIosOrientedRuntime) return;
    final route = ModalRoute.of(context);
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final api = ref.read(checkoutApiProvider);
      final result = recheck
          ? await api.recheckSpecialOffer(
              widget.orderId,
              _result!['revision'] as int,
            )
          : await api.specialOfferResult(widget.orderId);
      if (!_current || route?.isCurrent != true) return;
      if (result['order_id'] != widget.orderId ||
          !{
            'pending',
            'blocked',
            'fulfilled',
            'refunded',
            'canceled',
          }.contains(result['status']) ||
          result['can_recheck'] is! bool ||
          result['message'] is! String ||
          (result['can_recheck'] == true &&
              ((!{'blocked', 'pending'}.contains(result['status'])) ||
                  result['revision'] is! int)) ||
          (result['checkout_url'] != null &&
              (result['recovery_action'] != 'resume_checkout' ||
                  result['status'] != 'pending' ||
                  result['checkout_url'] is! String ||
                  !isVerifiedHostedCheckoutUrl(
                    result['checkout_url'] as String,
                  )))) {
        throw const FormatException('Köpets status kunde inte verifieras.');
      }
      final quote = result['price_quote'] == null
          ? null
          : SpecialOfferPriceQuote.fromResponse(result['price_quote']);
      final displayDates = result['display_dates'];
      if (displayDates != null &&
          (displayDates is! Map ||
              displayDates.values.any(
                (value) => value != null && value is! String,
              ))) {
        throw const FormatException('Köpets datum kunde inte verifieras.');
      }
      if (_current) {
        if (result['status'] == 'fulfilled' || result['status'] == 'refunded') {
          ref.invalidate(specialOfferPackageViewProvider);
          unawaited(_refreshMembership());
        }
        setState(() {
          _result = result;
          _priceQuote = quote;
          _courses = _readCourses(result['purchased_courses']);
          _courseError = null;
        });
        if (widget.scope.isAuthenticated &&
            result['status'] == 'fulfilled' &&
            result['payment_status'] == 'settled' &&
            quote != null) {
          unawaited(
            ref
                .read(consentServiceProvider.notifier)
                .trackPurchase(
                  orderId: widget.orderId,
                  amountMinorUnits: quote.payableAmountCents,
                  currency: quote.currency,
                ),
          );
        }
        final offerId = result['special_offer_id'];
        if (mounted &&
            widget.cancelled &&
            result['status'] == 'pending' &&
            offerId is String &&
            _validId(offerId)) {
          context.go(RoutePath.specialOfferWithId(offerId));
        }
      }
    } catch (_) {
      if (_current) {
        setState(() {
          if (refreshLinks) {
            _courseError = 'Kurslänkarna kunde inte uppdateras. Försök igen.';
          } else {
            _result = null;
            _priceQuote = null;
            _error = 'Köpets status kunde inte hämtas. Försök igen.';
          }
        });
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }

  Future<void> _refreshMembership() async {
    try {
      if (ref.read(authControllerProvider).hasStoredToken) {
        await ref.read(authControllerProvider.notifier).refreshEntryState();
      }
    } catch (_) {
    }
  }

  bool _validId(String value) => RegExp(
    r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$',
  ).hasMatch(value);

  List<({String id, String title})> _readCourses(Object? raw) {
    final courses = <({String id, String title})>[];
    final ids = <String>{};
    if (raw is! List) return [];
    for (final row in raw) {
      if (row is! Map) return [];
      final id = row['course_id'];
      final title = row['title'];
      if (id is! String ||
          !_validId(id) ||
          !ids.add(id.toLowerCase()) ||
          title is! String ||
          title.trim().isEmpty) {
        return [];
      }
      courses.add((id: id, title: title));
    }
    return courses;
  }

  Future<void> _openCourse(String courseId) async {
    if (!_current || _busy) return;
    final receipt = _result;
    final route = ModalRoute.of(context);
    setState(() {
      _busy = true;
      _courseError = null;
    });
    try {
      final provider = courseEntryViewProvider(courseId);
      ref.invalidate(provider);
      final entry = await ref.read(provider.future);
      if (!_current ||
          !identical(receipt, _result) ||
          route?.isCurrent != true) {
        return;
      }
      final slug = entry.course.slug;
      if (!widget.scope.isAuthenticated ||
          entry.course.id != courseId ||
          !entry.access.isEnrolled ||
          !isValidSlug(slug) ||
          slug == '.' ||
          slug == '..' ||
          slug.contains(RegExp(r'[/\\?#]'))) {
        throw StateError('Purchased course entry unavailable');
      }
      context.go(RoutePath.courseWithSlug(Uri.encodeComponent(slug)));
    } catch (_) {
      if (_current && identical(receipt, _result) && route?.isCurrent == true) {
        setState(() => _courseError = 'Kursen kunde inte öppnas. Försök igen.');
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => AppScaffold(
    title: 'Ditt paketköp',
    useBasePage: false,
    body: Center(
      child: SingleChildScrollView(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (_result != null) Text(_result!['message'] as String),
              if (_result?['status'] == 'fulfilled') ...[
                _dateLine('Utbildningen börjar', 'education_start'),
                _dateLine('Utbildningen slutar', 'education_end'),
                _dateLine(
                  'Den tillagda medlemstiden börjar',
                  'membership_credit_start',
                ),
                _dateLine('Din medlemstid gäller till', 'access_ends_at'),
                if (_result?['billing_status'] == 'confirmed')
                  _dateLine('Nästa debitering', 'next_billing_at'),
              ],
              if (_priceQuote != null) ...[
                const SizedBox(height: 16),
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 480),
                  child: SpecialOfferPriceBreakdown(
                    quote: _priceQuote!,
                    totalLabel: 'Köpbelopp',
                  ),
                ),
              ],
              if (_result?['status'] == 'blocked' &&
                  _result?['can_recheck'] != true)
                const Text(
                  'Kontakta support för att granska den kvarstående leveransen.',
                ),
              if (_error != null) Text(_error!),
              if (_busy) const CircularProgressIndicator(),
              if (_result?['status'] == 'fulfilled') ...[
                if (_courses.isEmpty) ...[
                  Text(
                    _courseError ?? 'Kurslänkarna för köpet kunde inte hämtas.',
                  ),
                  OutlinedButton(
                    onPressed: _busy ? null : () => _read(refreshLinks: true),
                    child: const Text('Hämta kurslänkar igen'),
                  ),
                ] else ...[
                  if (_courses.length > 1)
                    const Text('Välj kurs i utbildningen'),
                  for (final course in _courses)
                    FilledButton(
                      onPressed: _busy ? null : () => _openCourse(course.id),
                      child: Text(
                        _courses.length == 1
                            ? 'Öppna utbildningen'
                            : course.title,
                      ),
                    ),
                  if (_courseError != null) Text(_courseError!),
                ],
              ],
              if (_result?['status'] == 'fulfilled' &&
                  const {
                    'pending',
                    'requires_review',
                  }.contains(_result?['billing_status'])) ...[
                const SizedBox(height: 16),
                const Text('Medlemsbetalning'),
                OutlinedButton(
                  onPressed: _busy ? null : _read,
                  child: const Text('Hämta medlemsstatus'),
                ),
                TextButton(
                  onPressed: () => context.go(RoutePath.profileSubscription),
                  child: const Text('Visa mitt medlemskap'),
                ),
              ],
              if (_result?['can_recheck'] == true &&
                  !ref.watch(appConfigProvider).isIosOrientedRuntime)
                FilledButton(
                  onPressed: _busy ? null : () => _read(recheck: true),
                  child: const Text('Kontrollera igen'),
                ),
              if (_result?['recovery_action'] == 'resume_checkout' &&
                  _result?['checkout_url'] is String &&
                  !ref.watch(appConfigProvider).isIosOrientedRuntime)
                FilledButton(
                  onPressed: _busy ? null : _resumeCheckout,
                  child: const Text('Fortsätt i samma kassa'),
                ),
              if (_error != null || _result?['status'] == 'pending')
                OutlinedButton(
                  onPressed: _busy ? null : _read,
                  child: const Text('Hämta köpstatus'),
                ),
              if (_result?['special_offer_id'] is String &&
                  _validId(_result!['special_offer_id'] as String))
                TextButton(
                  onPressed: () => context.go(
                    RoutePath.specialOfferWithId(
                      _result!['special_offer_id'] as String,
                    ),
                  ),
                  child: const Text('Tillbaka till erbjudandet'),
                ),
            ],
          ),
        ),
      ),
    ),
  );

  Widget _dateLine(String label, String key) {
    final value = (_result?['display_dates'] as Map?)?[key];
    return value is String
        ? Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text('$label: $value'),
          )
        : const SizedBox.shrink();
  }

  Future<void> _resumeCheckout() async {
    if (!_current || ref.read(appConfigProvider).isIosOrientedRuntime) return;
    setState(() => _busy = true);
    try {
      await ref.read(educationResultCheckoutRedirectProvider)(
        _result!['checkout_url'] as String,
      );
    } catch (_) {
      if (_current) {
        setState(() => _error = 'Kassan kunde inte öppnas. Försök igen.');
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }
}
