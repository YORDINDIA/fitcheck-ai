import 'package:freezed_annotation/freezed_annotation.dart';

import '../../../core/utils/changed_fields.dart';
import '../../../core/utils/server_timestamp.dart';
import '../../../domain/constants/use_cases.dart';
import '../../../domain/enums/category.dart';
import '../../../domain/enums/condition.dart';
import 'extraction_events.dart';

// ignore_for_file: invalid_annotation_target
// `@JsonKey` on freezed constructor params is the idiomatic, supported usage
// (freezed FAQ); the analyzer emits a false-positive warning for it.
part 'item_model.freezed.dart';
part 'item_model.g.dart';

/// Item model for wardrobe items
@freezed
abstract class ItemModel with _$ItemModel {
  const factory ItemModel({
    required String id,
    @JsonKey(name: 'user_id') required String userId,
    required String name,
    String? description,
    required Category category,
    List<String>? colors,
    String? brand,
    String? size,
    String? material,
    String? pattern,
    required Condition condition,
    double? price,
    @JsonKey(name: 'purchase_date') DateTime? purchaseDate,
    String? location,
    @JsonKey(name: 'is_favorite') @Default(false) bool isFavorite,
    List<String>? tags,
    @JsonKey(name: 'occasion_tags') List<String>? occasionTags,
    @JsonKey(name: 'item_images') List<ItemImage>? itemImages,
    @JsonKey(name: 'worn_count') @Default(0) int wornCount,
    @JsonKey(name: 'last_worn_at', fromJson: serverTimestamp) DateTime? lastWornAt,
    @JsonKey(name: 'created_at', fromJson: serverTimestamp) DateTime? createdAt,
    @JsonKey(name: 'updated_at', fromJson: serverTimestamp) DateTime? updatedAt,
  }) = _ItemModel;

  factory ItemModel.fromJson(Map<String, dynamic> json) =>
      _$ItemModelFromJson(json);
}

extension ItemModelImages on ItemModel {
  /// The primary image, else the first one. The API does not order images.
  ItemImage? get primaryImage {
    final images = itemImages ?? const <ItemImage>[];
    for (final image in images) {
      if (image.isPrimary) return image;
    }
    return images.isEmpty ? null : images.first;
  }
}

/// Item image model
@freezed
abstract class ItemImage with _$ItemImage {
  const factory ItemImage({
    required String id,
    required String url,

    /// Durable bucket key. The API serves short-lived presigned URLs
    /// materialized from this key at read time; keeping it lets clients
    /// re-mint a fresh URL when the cached one expires (see
    /// AppImage's remint fallback).
    @JsonKey(name: 'storage_path') String? storagePath,
    @JsonKey(name: 'is_primary') @Default(false) bool isPrimary,
    int? width,
    int? height,
    String? blurhash,
  }) = _ItemImage;

  factory ItemImage.fromJson(Map<String, dynamic> json) =>
      _$ItemImageFromJson(json);
}

/// Create item request model
@freezed
abstract class CreateItemRequest with _$CreateItemRequest {
  const factory CreateItemRequest({
    required String name,
    String? description,
    required Category category,
    List<String>? colors,
    String? brand,
    String? size,
    String? material,
    String? pattern,
    @Default(Condition.clean) Condition condition,
    double? price,
    @JsonKey(name: 'purchase_date') DateTime? purchaseDate,
    String? location,
    List<String>? tags,
    @JsonKey(name: 'occasion_tags') List<String>? occasionTags,
  }) = _CreateItemRequest;

  factory CreateItemRequest.fromJson(Map<String, dynamic> json) =>
      _$CreateItemRequestFromJson(json);
}

/// The fields of an item its edit form shows, as `PUT /items/{id}` names them.
/// Null (or an empty list) clears a field. Build one from the item and one from
/// the form, and send their `changedFields`.
Map<String, Object?> itemEditFields({
  required String name,
  required String? description,
  required Category category,
  required Iterable<String>? colors,
  required String? brand,
  required String? size,
  required String? material,
  required String? pattern,
  required Condition condition,
  required double? price,
  required String? location,
  required Iterable<String>? occasionTags,
}) => {
  'name': name.trim(),
  'notes': textOrNull(description),
  'category': category.value,
  // The server stores both lists in this form.
  'colors': UseCases.normalizeList(colors),
  'brand': textOrNull(brand),
  'size': textOrNull(size),
  'material': textOrNull(material),
  'pattern': textOrNull(pattern),
  'condition': condition.value,
  'price': price,
  'purchase_location': textOrNull(location),
  'occasion_tags': UseCases.normalizeList(occasionTags),
};

/// Items list response model
@freezed
abstract class ItemsListResponse with _$ItemsListResponse {
  const factory ItemsListResponse({
    required List<ItemModel> items,
    required int total,
    required int page,
    required int limit,
    @JsonKey(name: 'has_more') required bool hasMore,
  }) = _ItemsListResponse;

  factory ItemsListResponse.fromJson(Map<String, dynamic> json) =>
      _$ItemsListResponseFromJson(json);
}

/// Detected item data from synchronous AI extraction (actual backend format)
@freezed
abstract class DetectedItemData with _$DetectedItemData {
  const factory DetectedItemData({
    required String tempId,
    required String category,
    @JsonKey(name: 'sub_category') String? subCategory,
    List<String>? colors,
    String? material,
    String? pattern,
    String? brand,
    required double confidence,
    @JsonKey(name: 'detailed_description') String? detailedDescription,
    @JsonKey(name: 'person_id') String? personId,
    @JsonKey(name: 'person_label') String? personLabel,
    @JsonKey(name: 'is_current_user_person')
    @Default(false)
    bool isCurrentUserPerson,
    @JsonKey(name: 'include_in_wardrobe') @Default(true) bool includeInWardrobe,
    @Default('detected') String status,
  }) = _DetectedItemData;

  factory DetectedItemData.fromJson(Map<String, dynamic> json) {
    // Defensive parsing to handle backend inconsistencies
    return DetectedItemData(
      tempId: json['temp_id']?.toString() ?? 'unknown',
      category: json['category']?.toString() ?? 'other',
      subCategory: json['sub_category']?.toString(),
      colors: (json['colors'] as List<dynamic>?)
          ?.map((e) => e?.toString())
          .where((s) => s != null)
          .cast<String>()
          .toList(),
      material: json['material']?.toString(),
      pattern: json['pattern']?.toString(),
      brand: json['brand']?.toString(),
      confidence: (json['confidence'] as num?)?.toDouble() ?? 0.0,
      detailedDescription: json['detailed_description']?.toString(),
      personId: json['person_id']?.toString(),
      personLabel: json['person_label']?.toString(),
      isCurrentUserPerson: json['is_current_user_person'] == true,
      includeInWardrobe: json['include_in_wardrobe'] is bool
          ? json['include_in_wardrobe'] as bool
          : true,
      status: json['status']?.toString() ?? 'detected',
    );
  }
}

/// Enhanced DetectedItemData with product image generation support
@freezed
abstract class DetectedItemDataWithImage with _$DetectedItemDataWithImage {
  const factory DetectedItemDataWithImage({
    required String tempId,
    required String category,
    @JsonKey(name: 'sub_category') String? subCategory,
    List<String>? colors,
    String? material,
    String? pattern,
    String? brand,
    required double confidence,
    @JsonKey(name: 'detailed_description') String? detailedDescription,
    @JsonKey(name: 'person_id') String? personId,
    @JsonKey(name: 'person_label') String? personLabel,
    @JsonKey(name: 'is_current_user_person')
    @Default(false)
    bool isCurrentUserPerson,
    @JsonKey(name: 'include_in_wardrobe') @Default(true) bool includeInWardrobe,
    @Default('detected') String status,

    /// Generated product image (data URL format: data:image/png;base64,...)
    String? generatedImageUrl,

    /// Error message if generation failed
    String? generationError,

    /// User-editable name
    String? name,

    /// User-editable tags
    List<String>? tags,
  }) = _DetectedItemDataWithImage;

  factory DetectedItemDataWithImage.fromJson(Map<String, dynamic> json) {
    return DetectedItemDataWithImage(
      tempId: json['temp_id']?.toString() ?? 'unknown',
      category: json['category']?.toString() ?? 'other',
      subCategory: json['sub_category']?.toString(),
      colors: (json['colors'] as List<dynamic>?)
          ?.map((e) => e?.toString())
          .where((s) => s != null)
          .cast<String>()
          .toList(),
      material: json['material']?.toString(),
      pattern: json['pattern']?.toString(),
      brand: json['brand']?.toString(),
      confidence: (json['confidence'] as num?)?.toDouble() ?? 0.0,
      detailedDescription: json['detailed_description']?.toString(),
      personId: json['person_id']?.toString() ?? json['personId']?.toString(),
      personLabel:
          json['person_label']?.toString() ?? json['personLabel']?.toString(),
      isCurrentUserPerson:
          json['is_current_user_person'] == true ||
          json['isCurrentUserPerson'] == true,
      includeInWardrobe: json['include_in_wardrobe'] is bool
          ? json['include_in_wardrobe'] as bool
          : (json['includeInWardrobe'] is bool
                ? json['includeInWardrobe'] as bool
                : true),
      status: json['status']?.toString() ?? 'detected',
      generatedImageUrl: generatedImageSource(json),
      generationError:
          json['generation_error']?.toString() ??
          json['generationError']?.toString(),
      name: json['name']?.toString(),
      tags: (json['tags'] as List<dynamic>?)
          ?.map((e) => e?.toString())
          .where((s) => s != null)
          .cast<String>()
          .toList(),
    );
  }
}
