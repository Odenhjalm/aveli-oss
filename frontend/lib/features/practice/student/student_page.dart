import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/features/payments/presentation/company_session_checkout_dialog.dart'
    show bookingTelephone;
import 'package:aveli/features/payments/presentation/company_session_entry.dart'
    show sessionSwedishTime;
import 'booking_input.dart';
import 'student_controller.dart';
import 'student_models.dart';
import 'student_repository.dart';
import 'student_reflection_editor.dart';
import '../materials/practice_material_models.dart';
import '../materials/practice_material_repository.dart';
import '../materials/practice_material_panel.dart';

class StudentPracticePage extends StatelessWidget {
  const StudentPracticePage({
    super.key,
    required this.familyId,
    required this.roundRef,
    this.onEvidenceChanged,
  });
  final String familyId, roundRef;
  final VoidCallback? onEvidenceChanged;
  @override
  Widget build(BuildContext context) => AppScaffold(
    title: '',
    neutralBackground: true,
    showHomeAction: false,
    useBasePage: false,
    body: SingleChildScrollView(
      padding: const EdgeInsets.all(20),
      child: StudentPracticePanel(
        familyId: familyId,
        roundRef: roundRef,
        onEvidenceChanged: onEvidenceChanged,
      ),
    ),
  );
}

class StudentPracticePanel extends ConsumerStatefulWidget {
  const StudentPracticePanel({
    super.key,
    required this.familyId,
    required this.roundRef,
    this.onEvidenceChanged,
    this.showMaterials = true,
  });
  final String familyId, roundRef;
  final VoidCallback? onEvidenceChanged;
  final bool showMaterials;
  @override
  ConsumerState<StudentPracticePanel> createState() =>
      _StudentPracticePanelState();
}

class _StudentPracticePanelState extends ConsumerState<StudentPracticePanel>
    with WidgetsBindingObserver {
  StudentController? _controller;
  String? _session;
  bool _foreground = true;
  final _name = TextEditingController(),
      _phone = TextEditingController(),
      _startsAt = TextEditingController();
  String? _contactRevision;
  String? _phoneError;
  DateTime? _date;
  TimeOfDay? _time;
  String? _offset;
  List<String> _offsets = const [];
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _session = ref.read(authSessionScopeProvider).cacheKey;
    _replace();
  }

  void _replace() {
    _controller?.removeListener(_changed);
    _controller?.dispose();
    _controller = null;
    _name.clear();
    _phone.clear();
    _startsAt.clear();
    _contactRevision = null;
    _phoneError = null;
    _date = null;
    _time = null;
    _offset = null;
    _offsets = const [];
    final session = _session;
    if (session == null || !_foreground) return;
    final c = _controller = StudentController(
      repository: ref.read(studentPracticeRepositoryProvider),
      familyId: widget.familyId,
      roundRef: widget.roundRef,
      session: session,
    );
    c.addListener(_changed);
    scheduleMicrotask(c.load);
  }

  void _changed() {
    if (!mounted) return;
    final c = _controller;
    if (c?.contact != null && c!.contact!.revision != _contactRevision) {
      _contactRevision = c.contact!.revision;
      _name.text = c.contact!.name ?? '';
      _phone.text = c.contact!.phone ?? '';
    }
    if (c?.workspace == null) {
      _name.clear();
      _phone.clear();
      _startsAt.clear();
      _contactRevision = null;
      _phoneError = null;
      _date = null;
      _time = null;
      _offset = null;
      _offsets = const [];
    }
    setState(() {});
  }

  @override
  void didUpdateWidget(covariant StudentPracticePanel oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.familyId != widget.familyId ||
        oldWidget.roundRef != widget.roundRef) {
      _replace();
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    final foreground =
        state == AppLifecycleState.resumed ||
        state == AppLifecycleState.inactive;
    if (foreground == _foreground || !mounted) return;
    setState(() {
      _foreground = foreground;
      if (_controller?.hasPending != true) _replace();
    });
    if (!foreground) WidgetsBinding.instance.scheduleForcedFrame();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _controller?.removeListener(_changed);
    _controller?.dispose();
    _name.dispose();
    _phone.dispose();
    _startsAt.dispose();
    super.dispose();
  }

  Future<void> _submit(StudentCommand command, String kind) async {
    final c = _controller!;
    await c.submit(command, kind);
    if (mounted &&
        identical(c, _controller) &&
        !c.hasPending &&
        c.failure == null) {
      widget.onEvidenceChanged?.call();
    }
  }

  Widget _text(String value) =>
      Padding(padding: const EdgeInsets.only(top: 8), child: Text(value));
  Future<void> _chooseTime() async {
    final controller = _controller;
    final now = sessionSwedishTime(DateTime.now());
    final today = DateTime(now.year, now.month, now.day);
    final date = await showDatePicker(
      context: context,
      initialDate: _date ?? today,
      currentDate: today,
      firstDate: DateTime(1900),
      lastDate: DateTime(2100),
    );
    if (!mounted || date == null || !identical(controller, _controller)) return;
    final time = await showTimePicker(
      context: context,
      initialTime: _time ?? TimeOfDay.fromDateTime(now),
    );
    if (!mounted || time == null || !identical(controller, _controller)) return;
    setState(() {
      _date = date;
      _time = time;
      _offsets = practiceBookingOffsets(date, time);
      _offset = _offsets.length == 1 ? _offsets.single : null;
      final locale = MaterialLocalizations.of(context);
      _startsAt.text =
          '${locale.formatMediumDate(date)} ${locale.formatTimeOfDay(time, alwaysUse24HourFormat: true)}';
    });
  }

  String _slotInstant() {
    final date = _date!, time = _time!;
    String two(int n) => n.toString().padLeft(2, '0');
    return '${date.year}-${two(date.month)}-${two(date.day)}T${two(time.hour)}:${two(time.minute)}:00$_offset';
  }

  Widget _button(StudentAction? action, VoidCallback callback, bool enabled) =>
      action == null
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(top: 8, right: 8),
          child: OutlinedButton(
            onPressed: enabled ? callback : null,
            child: Text(action.label),
          ),
        );
  @override
  Widget build(BuildContext context) {
    ref.listen(authSessionScopeProvider.select((s) => s.cacheKey), (_, value) {
      if (_session != value) {
        setState(() {
          _session = value;
          _replace();
        });
      }
    });
    final c = _controller;
    if (c == null || !_foreground) return const SizedBox.shrink();
    final text = c.text;
    if (c.loading) {
      return Column(
        children: [
          const LinearProgressIndicator(),
          if (text != null)
            _text(text.text('practice.bootstrap.member.loading')),
        ],
      );
    }
    final w = c.workspace,
        r = c.requirements,
        contact = c.contact,
        link = c.link,
        slots = c.slots;
    final enabled = !c.busy && !c.hasPending;
    final failure = c.failure;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (failure != null && (failure.message != null || text != null))
          _text(
            failure.message ??
                text!.text(
                  failure.technical
                      ? 'practice.bootstrap.member.technical_failed'
                      : 'practice.bootstrap.member.load_failed',
                ),
          ),
        if (c.busy) const LinearProgressIndicator(),
        if (c.hasPending && text != null)
          Wrap(
            children: [
              OutlinedButton(
                onPressed: c.busy ? null : c.retry,
                child: Text(text.text('practice.bootstrap.member.retry')),
              ),
              OutlinedButton(
                onPressed: c.busy ? null : c.resolvePending,
                child: Text(
                  w?.text.text('practice.action.read_command') ??
                      text.text('practice.bootstrap.member.retry'),
                ),
              ),
            ],
          ),
        if (!c.hasPending && text != null)
          Align(
            alignment: Alignment.centerRight,
            child: TextButton(
              onPressed: enabled
                  ? () async {
                      await c.load();
                      if (mounted &&
                          identical(c, _controller) &&
                          c.failure == null) {
                        widget.onEvidenceChanged?.call();
                      }
                    }
                  : null,
              child: Text(text.text('practice.bootstrap.member.retry')),
            ),
          ),
        if (text == null && !c.loading)
          IconButton(
            onPressed: enabled ? c.load : null,
            icon: const Icon(Icons.refresh),
          ),
        if (c.receipt != null) _text(c.receipt!),
        if (w != null) ...[
          Text(
            w.presentation.text('title'),
            style: Theme.of(context).textTheme.titleLarge,
          ),
          _text(w.presentation.text('body')),
          for (final line in w.progressTexts) _text(line),
        ],
        if (r != null && w != null && widget.showMaterials) ...[
          const SizedBox(height: 20),
          PracticeMaterialPanel(
            key: ValueKey((
              _session,
              widget.familyId,
              widget.roundRef,
              w.versionRef,
            )),
            repository: PracticeMaterialRepository(c.repository.client),
            definition: PracticeMaterialDefinition(
              familyId: widget.familyId,
              roundRef: widget.roundRef,
              versionRef: w.versionRef,
              method: r.methodText,
              templateRef: r.templateRef,
              templateLabel: r.templateLabel,
              pdfRefs: r.pdfRefs,
              pdfLabels: r.pdfLabels,
              presentation: r.presentation,
            ),
            onRefreshRequirements: () => unawaited(c.load()),
          ),
        ],
        if (contact != null &&
            w != null &&
            studentAction(w.actions, 'edit_contact') != null) ...[
          const SizedBox(height: 20),
          Text(
            contact.presentation.text('title'),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          _text(contact.presentation.text('body')),
          TextField(
            controller: _name,
            enabled: enabled,
            decoration: InputDecoration(labelText: contact.nameLabel),
            autocorrect: false,
            enableSuggestions: false,
          ),
          TextField(
            key: const ValueKey('practice-contact-phone'),
            controller: _phone,
            enabled: enabled,
            decoration: InputDecoration(
              labelText: contact.phoneLabel,
              errorText: _phoneError,
              errorMaxLines: 3,
            ),
            keyboardType: TextInputType.phone,
            onChanged: (_) {
              if (_phoneError != null) setState(() => _phoneError = null);
            },
          ),
          _button(studentAction(contact.actions, 'save_contact'), () {
            final phone = bookingTelephone(_phone.text);
            if (phone == null) {
              setState(() {
                _phoneError =
                    'Ange ett giltigt telefonnummer, till exempel 070 174 06 08.';
              });
              return;
            }
            _submit(
              c.repository.saveContact(contact, _name.text, phone),
              'contact',
            );
          }, enabled),
        ],
        if (link != null) ...[
          const SizedBox(height: 20),
          Text(
            link.presentation.text('title'),
            style: Theme.of(context).textTheme.titleMedium,
          ),
          _text(link.presentation.text('body')),
          if (link.presentation.optional('status') != null)
            _text(link.presentation.text('status')),
          Wrap(
            children: [
              _button(
                studentAction(link.actions, 'create_link'),
                () => _submit(
                  c.repository.changeLink(
                    widget.familyId,
                    widget.roundRef,
                    link,
                    rotate: false,
                  ),
                  'link',
                ),
                enabled,
              ),
              _button(
                studentAction(link.actions, 'rotate_link'),
                () => _submit(
                  c.repository.changeLink(
                    widget.familyId,
                    widget.roundRef,
                    link,
                    rotate: true,
                  ),
                  'link',
                ),
                enabled,
              ),
              _button(
                studentAction(link.actions, 'revoke_link'),
                () => _submit(c.repository.revokeLink(link), 'link'),
                enabled,
              ),
              _button(
                studentAction(link.actions, 'copy_link'),
                () => Clipboard.setData(ClipboardData(text: link.url!)),
                enabled,
              ),
            ],
          ),
        ],
        if (slots != null && w != null) ...[
          const SizedBox(height: 20),
          _text(slots.presentation.text('body')),
          if (studentAction(w.actions, 'create_slot') != null) ...[
            TextField(
              key: const ValueKey('practice-start-time'),
              controller: _startsAt,
              enabled: enabled,
              readOnly: true,
              onTap: _chooseTime,
              decoration: InputDecoration(
                labelText: slots.startsAtLabel,
                helperText: 'Svensk tid',
                errorText: _date != null && _time != null && _offsets.isEmpty
                    ? 'Tiden finns inte när klockan ställs om till sommartid. Välj en annan tid.'
                    : null,
                errorMaxLines: 3,
                suffixIcon: const Icon(Icons.calendar_month),
              ),
            ),
            if (_offsets.length == 2) ...[
              _text(
                'Den här tiden inträffar två gånger när vi går över till vintertid. Välj vilken du menar.',
              ),
              DropdownButton<String>(
                key: const ValueKey('practice-time-occurrence'),
                value: _offset,
                hint: const Text('Välj tillfälle'),
                items: const [
                  DropdownMenuItem(
                    value: '+02:00',
                    child: Text('Första gången (sommartid)'),
                  ),
                  DropdownMenuItem(
                    value: '+01:00',
                    child: Text('Andra gången (vintertid)'),
                  ),
                ],
                onChanged: enabled
                    ? (value) => setState(() => _offset = value)
                    : null,
              ),
            ],
            _text('${slots.durationLabel}: ${w.durationMinutes}'),
            _button(
              studentAction(w.actions, 'create_slot'),
              () => _submit(
                c.repository.createSlot(
                  widget.familyId,
                  widget.roundRef,
                  w,
                  _slotInstant(),
                ),
                'slot',
              ),
              enabled && _date != null && _time != null && _offset != null,
            ),
          ],
          for (final slot in c.slotItems)
            ListTile(
              contentPadding: EdgeInsets.zero,
              title: Text(slot.schedule),
              subtitle: Text(slot.presentation.text('body')),
              trailing: _button(
                studentAction(slot.actions, 'withdraw_slot'),
                () => _submit(c.repository.withdrawSlot(slot), 'slot'),
                enabled,
              ),
            ),
          if (slots.cursor != null)
            TextButton(
              onPressed: enabled ? () => c.loadMore(bookingList: false) : null,
              child: Text(slots.moreLabel!),
            ),
        ],
        if (c.bookings != null) ...[
          const SizedBox(height: 20),
          _text(c.bookings!.presentation.text('body')),
          for (final booking in c.bookingItems)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(booking.schedule),
                  _text(booking.recipient),
                  _text(booking.presentation.text('body')),
                  Wrap(
                    children: [
                      _button(
                        studentAction(booking.actions, 'view_booking'),
                        () => c.openReport(booking),
                        enabled,
                      ),
                      _button(
                        studentAction(booking.actions, 'cancel_booking'),
                        () => _submit(
                          c.repository.cancelBooking(booking),
                          'booking',
                        ),
                        enabled,
                      ),
                    ],
                  ),
                ],
              ),
            ),
          if (c.bookings!.cursor != null)
            TextButton(
              onPressed: enabled ? () => c.loadMore(bookingList: true) : null,
              child: Text(c.bookings!.moreLabel!),
            ),
        ],
        if (c.report != null)
          Padding(
            padding: const EdgeInsets.only(top: 24),
            child: StudentReflectionEditor(
              key: ValueKey('${c.report!.booking}:${c.reportEpoch}'),
              report: c.report!,
              disabled: !enabled,
              onSave: (variant, answers) => _submit(
                c.repository.saveReflection(c.report!, variant, answers),
                'reflection',
              ),
            ),
          ),
      ],
    );
  }
}
