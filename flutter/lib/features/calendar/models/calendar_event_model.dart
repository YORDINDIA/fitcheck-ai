import 'package:json_annotation/json_annotation.dart';

import '../../../core/utils/server_timestamp.dart';

part 'calendar_event_model.g.dart';

/// An event without a readable time still shows, as happening now.
DateTime _eventTime(Object? value) =>
    serverTimestamp(value) ?? DateTime.now();

@JsonSerializable()
class CalendarEventModel {
  final String id;
  final String title;
  final String? description;
  @JsonKey(name: 'start_time', fromJson: _eventTime)
  final DateTime startTime;
  @JsonKey(name: 'end_time', fromJson: _eventTime)
  final DateTime endTime;
  final String? location;
  @JsonKey(name: 'is_all_day')
  final bool isAllDay;
  @JsonKey(name: 'outfit_id')
  final String? outfitId;
  @JsonKey(name: 'outfit_image_url')
  final String? outfitImageUrl;
  final Map<String, dynamic>? metadata;
  @JsonKey(name: 'created_at', fromJson: serverTimestamp)
  final DateTime? createdAt;
  @JsonKey(name: 'updated_at', fromJson: serverTimestamp)
  final DateTime? updatedAt;

  CalendarEventModel({
    required this.id,
    required this.title,
    this.description,
    required this.startTime,
    required this.endTime,
    this.location,
    this.isAllDay = false,
    this.outfitId,
    this.outfitImageUrl,
    this.metadata,
    this.createdAt,
    this.updatedAt,
  });

  factory CalendarEventModel.fromJson(Map<String, dynamic> json) =>
      _$CalendarEventModelFromJson(json);

  Map<String, dynamic> toJson() => _$CalendarEventModelToJson(this);

  CalendarEventModel copyWith({
    String? id,
    String? title,
    String? description,
    DateTime? startTime,
    DateTime? endTime,
    String? location,
    bool? isAllDay,
    String? outfitId,
    bool clearOutfitId = false,
    String? outfitImageUrl,
    bool clearOutfitImageUrl = false,
    Map<String, dynamic>? metadata,
    DateTime? createdAt,
    DateTime? updatedAt,
  }) {
    return CalendarEventModel(
      id: id ?? this.id,
      title: title ?? this.title,
      description: description ?? this.description,
      startTime: startTime ?? this.startTime,
      endTime: endTime ?? this.endTime,
      location: location ?? this.location,
      isAllDay: isAllDay ?? this.isAllDay,
      outfitId: clearOutfitId ? null : (outfitId ?? this.outfitId),
      outfitImageUrl:
          clearOutfitImageUrl ? null : (outfitImageUrl ?? this.outfitImageUrl),
      metadata: metadata ?? this.metadata,
      createdAt: createdAt ?? this.createdAt,
      updatedAt: updatedAt ?? this.updatedAt,
    );
  }
}
