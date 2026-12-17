import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/presentation/practice_read_state.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'booking_terms.dart';
import 'recipient_controller.dart';
import 'recipient_models.dart';
import 'recipient_repository.dart';

class PracticeRecipientPage extends StatelessWidget {
  PracticeRecipientPage.invitation({
    super.key,
    required String token,
    String? rebooksBookingRef,
  }) : target = RecipientTarget('invitation', token, rebooksBookingRef);
  const PracticeRecipientPage.bookings({super.key})
    : target = const RecipientTarget('bookings');
  PracticeRecipientPage.booking({super.key, required String bookingRef})
    : target = RecipientTarget('booking', bookingRef);
  PracticeRecipientPage.response({super.key, required String bookingRef})
    : target = RecipientTarget('response', bookingRef);
  PracticeRecipientPage.receipt({super.key, required String receiptRef})
    : target = RecipientTarget('receipt', receiptRef);
  final RecipientTarget target;
  @override
  Widget build(BuildContext context) => AppScaffold(
    title: '',
    neutralBackground: true,
    showHomeAction: false,
    useBasePage: false,
    body: SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: PracticeRecipientView(target: target),
    ),
  );
}

class PracticeRecipientView extends ConsumerStatefulWidget {
  const PracticeRecipientView({super.key, required this.target});
  final RecipientTarget target;
  @override
  ConsumerState<PracticeRecipientView> createState() => _RecipientViewState();
}

class _RecipientViewState extends ConsumerState<PracticeRecipientView>
    with WidgetsBindingObserver {
  late final RecipientController controller;
  final _note = TextEditingController();
  bool? _held, _recommends;
  bool _notFamily = false;
  RecipientAction? _editing, _selectedSlot;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    controller = RecipientController(
      ref.read(recipientRepositoryProvider),
      widget.target,
      ref.read(authSessionScopeProvider).cacheKey,
    )..addListener(_changed);
    unawaited(controller.load());
  }

  void _changed() {
    if (!mounted) return;
    if (controller.error?.entryDenied == true || controller.data == null) {
      _clearForm();
    }
    if (widget.target.kind == 'invitation' &&
        !controller.loading &&
        controller.target.kind == 'booking' &&
        (controller.data is RecipientBooking &&
            (controller.data as RecipientBooking).termsReceipt != null)) {
      final booked = controller.target;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted &&
            controller.target == booked &&
            widget.target.kind == 'invitation' &&
            controller.session != null &&
            controller.data is RecipientBooking) {
          GoRouter.maybeOf(
            context,
          )?.go(RoutePath.practiceBookingWithRef(booked.ref!));
        }
      });
    }
    setState(() {});
  }

  void _clearForm() {
    _note.clear();
    _held = null;
    _recommends = null;
    _notFamily = false;
    _editing = null;
    _selectedSlot = null;
  }

  @override
  void didUpdateWidget(covariant PracticeRecipientView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.target != widget.target) {
      _clearForm();
      controller.bind(
        widget.target,
        ref.read(authSessionScopeProvider).cacheKey,
      );
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final foreground =
        state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive;
    if (!foreground) _clearForm();
    controller.lifecycle(foreground);
    if (!foreground) WidgetsBinding.instance.scheduleForcedFrame();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    controller.removeListener(_changed);
    controller.dispose();
    _note.dispose();
    super.dispose();
  }

  List<Widget> _prose(SurfacePresentation value) => [
    if (value.optional('title') case final title?)
      Text(title, style: Theme.of(context).textTheme.titleLarge),
    if (value.optional('body') case final body?) Text(body),
    if (value.optional('status') case final status?) Text(status),
  ];
  Widget _button(RecipientAction action) => TextButton(
    onPressed: controller.busy || controller.unresolved
        ? null
        : () => _act(action),
    child: Text(action.label),
  );

  void _navigate(String location) {
    _clearForm();
    context.go(location);
  }

  void _act(RecipientAction action) {
    final target = action.target;
    switch (action.kind) {
      case 'view_booking':
        _navigate(RoutePath.practiceBookingWithRef(target['booking_ref']!));
      case 'view_response':
        _navigate(RoutePath.practiceResponseWithRef(target['booking_ref']!));
      case 'view_receipt':
        _navigate(RoutePath.practiceReceiptWithRef(target['receipt_ref']!));
      case 'open_rebooking':
        final uri = Uri.tryParse(target['invitation_url']!);
        final parts = uri?.pathSegments;
        if (parts != null &&
            parts.length == 3 &&
            parts[0] == 'practice' &&
            parts[1] == 'invite') {
          _navigate(
            RoutePath.practiceInvitationWithToken(
              parts[2],
              rebooksBookingRef: target['rebooks_booking_ref'],
            ),
          );
        }
      case 'correct_response':
      case 'edit_note':
        if (action.kind == 'edit_note' &&
            controller.response?.noteCollectionOpen != true)
          return;
        final latest = controller.response?.latest;
        if (latest == null || latest.withdrawn) return;
        setState(() {
          _editing = action;
          _held = latest.held;
          _recommends = latest.recommends;
          _notFamily = latest.notFamily ?? false;
          _note.text = controller.response?.noteCollectionOpen == true
              ? latest.note ?? ''
              : '';
        });
      default:
        _submit(action);
    }
  }

  void _submit(RecipientAction action, {BookingTermsOffer? acceptedTerms}) {
    if (controller.busy || controller.unresolved) return;
    final command = RecipientCommand.fromAction(
      action,
      acceptedTerms: acceptedTerms,
      bookingRef: controller.response?.bookingRef,
      held: _held,
      recommends: _recommends,
      notFamily: _notFamily,
      note:
          controller.response?.noteCollectionOpen == true &&
              _note.text.isNotEmpty
          ? _note.text
          : null,
      expectedNoteRevision: controller.response?.latest?.noteRevision,
    );
    _clearForm();
    unawaited(controller.send(command));
  }

  List<Widget> _booking(RecipientBooking booking) => [
    Text(booking.provider),
    Text(booking.schedule),
    ..._prose(booking.presentation),
    if (booking.phone case final phone?)
      if (DateTime.now().isBefore(phone.visibleUntil)) ...[
        Text(phone.label),
        SelectableText(phone.number),
      ],
    ..._prose(booking.phonePresentation),
    if (booking.termsReceipt case final receipt?)
      BookingTermsReceiptView(
        key: ValueKey(booking.ref),
        receipt: receipt,
        bookingRef: booking.ref,
      ),
    for (final action in booking.actions) _button(action),
  ];
  Widget _slotButton(RecipientAction action, BookingTermsOffer? terms) {
    if (terms == null) return _button(action);
    if (identical(action, _selectedSlot)) {
      return BookingTermsReview(
        key: ValueKey((action.target['slot_ref'], terms.id, terms.hash)),
        terms: terms,
        onBack: () => setState(() => _selectedSlot = null),
        onBook: () => _submit(action, acceptedTerms: terms),
      );
    }
    return TextButton(
      onPressed: controller.busy || controller.unresolved
          ? null
          : () => setState(() => _selectedSlot = action),
      child: Text(terms.labels['select_slot']!),
    );
  }

  List<Widget> _receipt(RecipientProjection receipt) => [
    ..._prose(receipt.presentation),
    if (receipt is RecipientReceipt && receipt.processingPresentation != null)
      ..._prose(receipt.processingPresentation!),
  ];
  Widget _answer(
    String question,
    bool? selected,
    ValueChanged<bool?> changed,
  ) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Text(question),
      Wrap(
        spacing: 16,
        children: [
          for (final choice in [true, false])
            ChoiceChip(
              label: Text(
                controller.response!.questions[choice ? 'yes' : 'no']!,
              ),
              selected: selected == choice,
              onSelected: controller.busy || controller.unresolved
                  ? null
                  : (_) => setState(() => changed(choice)),
            ),
        ],
      ),
    ],
  );
  List<Widget> _response(RecipientResponse response) {
    final newAction = response.actions
        .where((a) => a.kind == 'respond')
        .firstOrNull;
    final edit = _editing?.kind == 'edit_note' && !response.noteCollectionOpen
        ? null
        : _editing;
    final formAction = edit ?? newAction;
    final noteOnly = edit?.kind == 'edit_note';
    final valid =
        (!response.noteCollectionOpen || _note.text.runes.length <= 500) &&
        (noteOnly || (_held != null && _recommends != null));
    return [
      ..._prose(response.presentation),
      ..._prose(response.rule),
      if (response.receipt case final receipt?) ..._receipt(receipt),
      if (response.latest case final latest?)
        if (!latest.withdrawn && formAction == null) ...[
          Text(response.questions['held_as_booked']!),
          Text(response.questions[latest.held == true ? 'yes' : 'no']!),
          Text(response.questions['recommends_provider']!),
          Text(response.questions[latest.recommends == true ? 'yes' : 'no']!),
          if (latest.note case final note?) ...[
            Text(response.questions['note_label']!),
            SelectableText(note),
          ],
        ],
      if (formAction != null) ...[
        if (!noteOnly) ...[
          _answer(
            response.questions['held_as_booked']!,
            _held,
            (value) => _held = value,
          ),
          _answer(
            response.questions['recommends_provider']!,
            _recommends,
            (value) => _recommends = value,
          ),
          CheckboxListTile(
            value: _notFamily,
            title: Text(response.attestation['label']!),
            subtitle: Text(response.attestation['help']!),
            onChanged: controller.busy || controller.unresolved
                ? null
                : (value) => setState(() => _notFamily = value ?? false),
          ),
          Text(response.attestation['limitation']!),
        ],
        if (response.noteCollectionOpen)
          TextField(
            key: const ValueKey('recipient-note'),
            controller: _note,
            minLines: 2,
            maxLines: 5,
            enabled: !controller.busy && !controller.unresolved,
            enableSuggestions: false,
            autocorrect: false,
            decoration: InputDecoration(
              labelText: response.questions['note_label'],
              helperText: response.questions['note_help'],
            ),
            onChanged: (_) => setState(() {}),
          ),
        if (!response.noteCollectionOpen)
          Text(response.questions['note_help']!),
        if (response.noteCollectionOpen && _note.text.runes.length > 500)
          if (controller.text?.textOrNull('practice.error.note_too_long')
              case final label?)
            Text(label),
        FilledButton(
          onPressed: valid && !controller.busy && !controller.unresolved
              ? () => _submit(formAction)
              : null,
          child: Text(formAction.label),
        ),
      ],
      for (final action in response.actions)
        if (action.kind != 'respond' &&
            action != edit &&
            (action.kind != 'edit_note' || response.noteCollectionOpen))
          _button(action),
    ];
  }

  @override
  Widget build(BuildContext context) {
    ref.listen<AuthSessionScope>(authSessionScopeProvider, (_, next) {
      _clearForm();
      controller.bind(widget.target, next.cacheKey);
    });
    final children = <Widget>[];
    if (controller.unresolved) {
      children.add(
        PracticeReadState(
          surface: 'recipient',
          loading: controller.busy,
          text: controller.bootstrap,
          error: controller.error,
          onRetry: controller.retryCommand,
        ),
      );
      if (controller.text?.textOrNull('practice.action.read_command')
          case final label?) {
        children.add(
          TextButton(
            onPressed: controller.busy ? null : controller.resolve,
            child: Text(label),
          ),
        );
      }
    } else if (controller.loading ||
        controller.error != null ||
        controller.data == null) {
      children.add(
        PracticeReadState(
          surface: 'recipient',
          loading: controller.loading,
          text: controller.bootstrap,
          error: controller.error,
          denied: controller.session == null,
          onRetry: () {
            _clearForm();
            unawaited(controller.load());
          },
        ),
      );
    }
    if (controller.notice case final notice?) children.add(Text(notice));
    if (controller.result case final result?) {
      children.addAll(_receipt(result));
      if (result is RecipientBooking && controller.data == null) {
        if (result.termsReceipt case final receipt?) {
          children.add(
            BookingTermsReceiptView(receipt: receipt, bookingRef: result.ref),
          );
        }
      }
    }
    if (controller.loading) {
      if (controller.data case RecipientBooking(
        :final ref,
        termsReceipt: final receipt?,
      )) {
        children.add(
          BookingTermsReceiptView(
            key: ValueKey(ref),
            receipt: receipt,
            bookingRef: ref,
          ),
        );
      }
    }
    if (!controller.loading) {
      for (final page in controller.pages) {
        switch (page) {
          case RecipientInvitation():
            children.addAll([
              ..._prose(page.presentation),
              Text(page.provider),
              Text(page.family),
              for (final slot in page.slots) ...[
                Text(slot.schedule),
                ..._prose(slot.presentation),
                for (final action in slot.actions)
                  _slotButton(action, page.terms),
              ],
            ]);
          case RecipientBookingList():
            children.addAll([
              ..._prose(page.presentation),
              for (final booking in page.items) ..._booking(booking),
            ]);
          case RecipientBooking():
            children.addAll(_booking(page));
          case RecipientReceipt():
            children.addAll(_receipt(page));
        }
      }
      if (controller.response case final response?) {
        children.addAll(_response(response));
      }
      final data = controller.data;
      final cursor = switch (data) {
        RecipientInvitation() => data.cursor,
        RecipientBookingList() => data.cursor,
        _ => null,
      };
      final label = switch (data) {
        RecipientInvitation() => data.moreLabel,
        RecipientBookingList() => data.moreLabel,
        _ => null,
      };
      if (cursor != null && label != null) {
        children.add(
          TextButton(
            onPressed: controller.unresolved
                ? null
                : () => controller.load(cursor: cursor),
            child: Text(label),
          ),
        );
      }
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final child in children)
          Padding(padding: const EdgeInsets.only(bottom: 12), child: child),
      ],
    );
  }
}
