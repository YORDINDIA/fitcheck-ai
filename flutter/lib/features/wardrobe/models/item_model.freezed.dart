// GENERATED CODE - DO NOT MODIFY BY HAND
// coverage:ignore-file
// ignore_for_file: type=lint
// ignore_for_file: unused_element, deprecated_member_use, deprecated_member_use_from_same_package, use_function_type_syntax_for_parameters, unnecessary_const, avoid_init_to_null, invalid_override_different_default_values_named, prefer_expression_function_bodies, annotate_overrides, invalid_annotation_target, unnecessary_question_mark

part of 'item_model.dart';

// **************************************************************************
// FreezedGenerator
// **************************************************************************

// dart format off
T _$identity<T>(T value) => value;

/// @nodoc
mixin _$ItemModel {

 String get id;@JsonKey(name: 'user_id') String get userId; String get name; String? get description; Category get category; List<String>? get colors; String? get brand; String? get size; String? get material; String? get pattern; Condition get condition; double? get price;@JsonKey(name: 'purchase_date') DateTime? get purchaseDate; String? get location;@JsonKey(name: 'is_favorite') bool get isFavorite; List<String>? get tags;@JsonKey(name: 'occasion_tags') List<String>? get occasionTags;@JsonKey(name: 'item_images') List<ItemImage>? get itemImages;@JsonKey(name: 'worn_count') int get wornCount;@JsonKey(name: 'last_worn_at', fromJson: serverTimestamp) DateTime? get lastWornAt;@JsonKey(name: 'created_at', fromJson: serverTimestamp) DateTime? get createdAt;@JsonKey(name: 'updated_at', fromJson: serverTimestamp) DateTime? get updatedAt;
/// Create a copy of ItemModel
/// with the given fields replaced by the non-null parameter values.
@JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
$ItemModelCopyWith<ItemModel> get copyWith => _$ItemModelCopyWithImpl<ItemModel>(this as ItemModel, _$identity);

  /// Serializes this ItemModel to a JSON map.
  Map<String, dynamic> toJson();


@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is ItemModel&&(identical(other.id, id) || other.id == id)&&(identical(other.userId, userId) || other.userId == userId)&&(identical(other.name, name) || other.name == name)&&(identical(other.description, description) || other.description == description)&&(identical(other.category, category) || other.category == category)&&const DeepCollectionEquality().equals(other.colors, colors)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.size, size) || other.size == size)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.condition, condition) || other.condition == condition)&&(identical(other.price, price) || other.price == price)&&(identical(other.purchaseDate, purchaseDate) || other.purchaseDate == purchaseDate)&&(identical(other.location, location) || other.location == location)&&(identical(other.isFavorite, isFavorite) || other.isFavorite == isFavorite)&&const DeepCollectionEquality().equals(other.tags, tags)&&const DeepCollectionEquality().equals(other.occasionTags, occasionTags)&&const DeepCollectionEquality().equals(other.itemImages, itemImages)&&(identical(other.wornCount, wornCount) || other.wornCount == wornCount)&&(identical(other.lastWornAt, lastWornAt) || other.lastWornAt == lastWornAt)&&(identical(other.createdAt, createdAt) || other.createdAt == createdAt)&&(identical(other.updatedAt, updatedAt) || other.updatedAt == updatedAt));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hashAll([runtimeType,id,userId,name,description,category,const DeepCollectionEquality().hash(colors),brand,size,material,pattern,condition,price,purchaseDate,location,isFavorite,const DeepCollectionEquality().hash(tags),const DeepCollectionEquality().hash(occasionTags),const DeepCollectionEquality().hash(itemImages),wornCount,lastWornAt,createdAt,updatedAt]);

@override
String toString() {
  return 'ItemModel(id: $id, userId: $userId, name: $name, description: $description, category: $category, colors: $colors, brand: $brand, size: $size, material: $material, pattern: $pattern, condition: $condition, price: $price, purchaseDate: $purchaseDate, location: $location, isFavorite: $isFavorite, tags: $tags, occasionTags: $occasionTags, itemImages: $itemImages, wornCount: $wornCount, lastWornAt: $lastWornAt, createdAt: $createdAt, updatedAt: $updatedAt)';
}


}

/// @nodoc
abstract mixin class $ItemModelCopyWith<$Res>  {
  factory $ItemModelCopyWith(ItemModel value, $Res Function(ItemModel) _then) = _$ItemModelCopyWithImpl;
@useResult
$Res call({
 String id,@JsonKey(name: 'user_id') String userId, String name, String? description, Category category, List<String>? colors, String? brand, String? size, String? material, String? pattern, Condition condition, double? price,@JsonKey(name: 'purchase_date') DateTime? purchaseDate, String? location,@JsonKey(name: 'is_favorite') bool isFavorite, List<String>? tags,@JsonKey(name: 'occasion_tags') List<String>? occasionTags,@JsonKey(name: 'item_images') List<ItemImage>? itemImages,@JsonKey(name: 'worn_count') int wornCount,@JsonKey(name: 'last_worn_at', fromJson: serverTimestamp) DateTime? lastWornAt,@JsonKey(name: 'created_at', fromJson: serverTimestamp) DateTime? createdAt,@JsonKey(name: 'updated_at', fromJson: serverTimestamp) DateTime? updatedAt
});




}
/// @nodoc
class _$ItemModelCopyWithImpl<$Res>
    implements $ItemModelCopyWith<$Res> {
  _$ItemModelCopyWithImpl(this._self, this._then);

  final ItemModel _self;
  final $Res Function(ItemModel) _then;

/// Create a copy of ItemModel
/// with the given fields replaced by the non-null parameter values.
@pragma('vm:prefer-inline') @override $Res call({Object? id = null,Object? userId = null,Object? name = null,Object? description = freezed,Object? category = null,Object? colors = freezed,Object? brand = freezed,Object? size = freezed,Object? material = freezed,Object? pattern = freezed,Object? condition = null,Object? price = freezed,Object? purchaseDate = freezed,Object? location = freezed,Object? isFavorite = null,Object? tags = freezed,Object? occasionTags = freezed,Object? itemImages = freezed,Object? wornCount = null,Object? lastWornAt = freezed,Object? createdAt = freezed,Object? updatedAt = freezed,}) {
  return _then(_self.copyWith(
id: null == id ? _self.id : id // ignore: cast_nullable_to_non_nullable
as String,userId: null == userId ? _self.userId : userId // ignore: cast_nullable_to_non_nullable
as String,name: null == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String,description: freezed == description ? _self.description : description // ignore: cast_nullable_to_non_nullable
as String?,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as Category,colors: freezed == colors ? _self.colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,size: freezed == size ? _self.size : size // ignore: cast_nullable_to_non_nullable
as String?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,condition: null == condition ? _self.condition : condition // ignore: cast_nullable_to_non_nullable
as Condition,price: freezed == price ? _self.price : price // ignore: cast_nullable_to_non_nullable
as double?,purchaseDate: freezed == purchaseDate ? _self.purchaseDate : purchaseDate // ignore: cast_nullable_to_non_nullable
as DateTime?,location: freezed == location ? _self.location : location // ignore: cast_nullable_to_non_nullable
as String?,isFavorite: null == isFavorite ? _self.isFavorite : isFavorite // ignore: cast_nullable_to_non_nullable
as bool,tags: freezed == tags ? _self.tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,occasionTags: freezed == occasionTags ? _self.occasionTags : occasionTags // ignore: cast_nullable_to_non_nullable
as List<String>?,itemImages: freezed == itemImages ? _self.itemImages : itemImages // ignore: cast_nullable_to_non_nullable
as List<ItemImage>?,wornCount: null == wornCount ? _self.wornCount : wornCount // ignore: cast_nullable_to_non_nullable
as int,lastWornAt: freezed == lastWornAt ? _self.lastWornAt : lastWornAt // ignore: cast_nullable_to_non_nullable
as DateTime?,createdAt: freezed == createdAt ? _self.createdAt : createdAt // ignore: cast_nullable_to_non_nullable
as DateTime?,updatedAt: freezed == updatedAt ? _self.updatedAt : updatedAt // ignore: cast_nullable_to_non_nullable
as DateTime?,
  ));
}

}


/// Adds pattern-matching-related methods to [ItemModel].
extension ItemModelPatterns on ItemModel {
/// A variant of `map` that fallback to returning `orElse`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeMap<TResult extends Object?>(TResult Function( _ItemModel value)?  $default,{required TResult orElse(),}){
final _that = this;
switch (_that) {
case _ItemModel() when $default != null:
return $default(_that);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// Callbacks receives the raw object, upcasted.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case final Subclass2 value:
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult map<TResult extends Object?>(TResult Function( _ItemModel value)  $default,){
final _that = this;
switch (_that) {
case _ItemModel():
return $default(_that);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `map` that fallback to returning `null`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? mapOrNull<TResult extends Object?>(TResult? Function( _ItemModel value)?  $default,){
final _that = this;
switch (_that) {
case _ItemModel() when $default != null:
return $default(_that);case _:
  return null;

}
}
/// A variant of `when` that fallback to an `orElse` callback.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeWhen<TResult extends Object?>(TResult Function( String id, @JsonKey(name: 'user_id')  String userId,  String name,  String? description,  Category category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition condition,  double? price, @JsonKey(name: 'purchase_date')  DateTime? purchaseDate,  String? location, @JsonKey(name: 'is_favorite')  bool isFavorite,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags, @JsonKey(name: 'item_images')  List<ItemImage>? itemImages, @JsonKey(name: 'worn_count')  int wornCount, @JsonKey(name: 'last_worn_at', fromJson: serverTimestamp)  DateTime? lastWornAt, @JsonKey(name: 'created_at', fromJson: serverTimestamp)  DateTime? createdAt, @JsonKey(name: 'updated_at', fromJson: serverTimestamp)  DateTime? updatedAt)?  $default,{required TResult orElse(),}) {final _that = this;
switch (_that) {
case _ItemModel() when $default != null:
return $default(_that.id,_that.userId,_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.isFavorite,_that.tags,_that.occasionTags,_that.itemImages,_that.wornCount,_that.lastWornAt,_that.createdAt,_that.updatedAt);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// As opposed to `map`, this offers destructuring.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case Subclass2(:final field2):
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult when<TResult extends Object?>(TResult Function( String id, @JsonKey(name: 'user_id')  String userId,  String name,  String? description,  Category category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition condition,  double? price, @JsonKey(name: 'purchase_date')  DateTime? purchaseDate,  String? location, @JsonKey(name: 'is_favorite')  bool isFavorite,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags, @JsonKey(name: 'item_images')  List<ItemImage>? itemImages, @JsonKey(name: 'worn_count')  int wornCount, @JsonKey(name: 'last_worn_at', fromJson: serverTimestamp)  DateTime? lastWornAt, @JsonKey(name: 'created_at', fromJson: serverTimestamp)  DateTime? createdAt, @JsonKey(name: 'updated_at', fromJson: serverTimestamp)  DateTime? updatedAt)  $default,) {final _that = this;
switch (_that) {
case _ItemModel():
return $default(_that.id,_that.userId,_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.isFavorite,_that.tags,_that.occasionTags,_that.itemImages,_that.wornCount,_that.lastWornAt,_that.createdAt,_that.updatedAt);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `when` that fallback to returning `null`
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? whenOrNull<TResult extends Object?>(TResult? Function( String id, @JsonKey(name: 'user_id')  String userId,  String name,  String? description,  Category category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition condition,  double? price, @JsonKey(name: 'purchase_date')  DateTime? purchaseDate,  String? location, @JsonKey(name: 'is_favorite')  bool isFavorite,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags, @JsonKey(name: 'item_images')  List<ItemImage>? itemImages, @JsonKey(name: 'worn_count')  int wornCount, @JsonKey(name: 'last_worn_at', fromJson: serverTimestamp)  DateTime? lastWornAt, @JsonKey(name: 'created_at', fromJson: serverTimestamp)  DateTime? createdAt, @JsonKey(name: 'updated_at', fromJson: serverTimestamp)  DateTime? updatedAt)?  $default,) {final _that = this;
switch (_that) {
case _ItemModel() when $default != null:
return $default(_that.id,_that.userId,_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.isFavorite,_that.tags,_that.occasionTags,_that.itemImages,_that.wornCount,_that.lastWornAt,_that.createdAt,_that.updatedAt);case _:
  return null;

}
}

}

/// @nodoc
@JsonSerializable()

class _ItemModel implements ItemModel {
  const _ItemModel({required this.id, @JsonKey(name: 'user_id') required this.userId, required this.name, this.description, required this.category, final  List<String>? colors, this.brand, this.size, this.material, this.pattern, required this.condition, this.price, @JsonKey(name: 'purchase_date') this.purchaseDate, this.location, @JsonKey(name: 'is_favorite') this.isFavorite = false, final  List<String>? tags, @JsonKey(name: 'occasion_tags') final  List<String>? occasionTags, @JsonKey(name: 'item_images') final  List<ItemImage>? itemImages, @JsonKey(name: 'worn_count') this.wornCount = 0, @JsonKey(name: 'last_worn_at', fromJson: serverTimestamp) this.lastWornAt, @JsonKey(name: 'created_at', fromJson: serverTimestamp) this.createdAt, @JsonKey(name: 'updated_at', fromJson: serverTimestamp) this.updatedAt}): _colors = colors,_tags = tags,_occasionTags = occasionTags,_itemImages = itemImages;
  factory _ItemModel.fromJson(Map<String, dynamic> json) => _$ItemModelFromJson(json);

@override final  String id;
@override@JsonKey(name: 'user_id') final  String userId;
@override final  String name;
@override final  String? description;
@override final  Category category;
 final  List<String>? _colors;
@override List<String>? get colors {
  final value = _colors;
  if (value == null) return null;
  if (_colors is EqualUnmodifiableListView) return _colors;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

@override final  String? brand;
@override final  String? size;
@override final  String? material;
@override final  String? pattern;
@override final  Condition condition;
@override final  double? price;
@override@JsonKey(name: 'purchase_date') final  DateTime? purchaseDate;
@override final  String? location;
@override@JsonKey(name: 'is_favorite') final  bool isFavorite;
 final  List<String>? _tags;
@override List<String>? get tags {
  final value = _tags;
  if (value == null) return null;
  if (_tags is EqualUnmodifiableListView) return _tags;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

 final  List<String>? _occasionTags;
@override@JsonKey(name: 'occasion_tags') List<String>? get occasionTags {
  final value = _occasionTags;
  if (value == null) return null;
  if (_occasionTags is EqualUnmodifiableListView) return _occasionTags;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

 final  List<ItemImage>? _itemImages;
@override@JsonKey(name: 'item_images') List<ItemImage>? get itemImages {
  final value = _itemImages;
  if (value == null) return null;
  if (_itemImages is EqualUnmodifiableListView) return _itemImages;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

@override@JsonKey(name: 'worn_count') final  int wornCount;
@override@JsonKey(name: 'last_worn_at', fromJson: serverTimestamp) final  DateTime? lastWornAt;
@override@JsonKey(name: 'created_at', fromJson: serverTimestamp) final  DateTime? createdAt;
@override@JsonKey(name: 'updated_at', fromJson: serverTimestamp) final  DateTime? updatedAt;

/// Create a copy of ItemModel
/// with the given fields replaced by the non-null parameter values.
@override @JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
_$ItemModelCopyWith<_ItemModel> get copyWith => __$ItemModelCopyWithImpl<_ItemModel>(this, _$identity);

@override
Map<String, dynamic> toJson() {
  return _$ItemModelToJson(this, );
}

@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is _ItemModel&&(identical(other.id, id) || other.id == id)&&(identical(other.userId, userId) || other.userId == userId)&&(identical(other.name, name) || other.name == name)&&(identical(other.description, description) || other.description == description)&&(identical(other.category, category) || other.category == category)&&const DeepCollectionEquality().equals(other._colors, _colors)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.size, size) || other.size == size)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.condition, condition) || other.condition == condition)&&(identical(other.price, price) || other.price == price)&&(identical(other.purchaseDate, purchaseDate) || other.purchaseDate == purchaseDate)&&(identical(other.location, location) || other.location == location)&&(identical(other.isFavorite, isFavorite) || other.isFavorite == isFavorite)&&const DeepCollectionEquality().equals(other._tags, _tags)&&const DeepCollectionEquality().equals(other._occasionTags, _occasionTags)&&const DeepCollectionEquality().equals(other._itemImages, _itemImages)&&(identical(other.wornCount, wornCount) || other.wornCount == wornCount)&&(identical(other.lastWornAt, lastWornAt) || other.lastWornAt == lastWornAt)&&(identical(other.createdAt, createdAt) || other.createdAt == createdAt)&&(identical(other.updatedAt, updatedAt) || other.updatedAt == updatedAt));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hashAll([runtimeType,id,userId,name,description,category,const DeepCollectionEquality().hash(_colors),brand,size,material,pattern,condition,price,purchaseDate,location,isFavorite,const DeepCollectionEquality().hash(_tags),const DeepCollectionEquality().hash(_occasionTags),const DeepCollectionEquality().hash(_itemImages),wornCount,lastWornAt,createdAt,updatedAt]);

@override
String toString() {
  return 'ItemModel(id: $id, userId: $userId, name: $name, description: $description, category: $category, colors: $colors, brand: $brand, size: $size, material: $material, pattern: $pattern, condition: $condition, price: $price, purchaseDate: $purchaseDate, location: $location, isFavorite: $isFavorite, tags: $tags, occasionTags: $occasionTags, itemImages: $itemImages, wornCount: $wornCount, lastWornAt: $lastWornAt, createdAt: $createdAt, updatedAt: $updatedAt)';
}


}

/// @nodoc
abstract mixin class _$ItemModelCopyWith<$Res> implements $ItemModelCopyWith<$Res> {
  factory _$ItemModelCopyWith(_ItemModel value, $Res Function(_ItemModel) _then) = __$ItemModelCopyWithImpl;
@override @useResult
$Res call({
 String id,@JsonKey(name: 'user_id') String userId, String name, String? description, Category category, List<String>? colors, String? brand, String? size, String? material, String? pattern, Condition condition, double? price,@JsonKey(name: 'purchase_date') DateTime? purchaseDate, String? location,@JsonKey(name: 'is_favorite') bool isFavorite, List<String>? tags,@JsonKey(name: 'occasion_tags') List<String>? occasionTags,@JsonKey(name: 'item_images') List<ItemImage>? itemImages,@JsonKey(name: 'worn_count') int wornCount,@JsonKey(name: 'last_worn_at', fromJson: serverTimestamp) DateTime? lastWornAt,@JsonKey(name: 'created_at', fromJson: serverTimestamp) DateTime? createdAt,@JsonKey(name: 'updated_at', fromJson: serverTimestamp) DateTime? updatedAt
});




}
/// @nodoc
class __$ItemModelCopyWithImpl<$Res>
    implements _$ItemModelCopyWith<$Res> {
  __$ItemModelCopyWithImpl(this._self, this._then);

  final _ItemModel _self;
  final $Res Function(_ItemModel) _then;

/// Create a copy of ItemModel
/// with the given fields replaced by the non-null parameter values.
@override @pragma('vm:prefer-inline') $Res call({Object? id = null,Object? userId = null,Object? name = null,Object? description = freezed,Object? category = null,Object? colors = freezed,Object? brand = freezed,Object? size = freezed,Object? material = freezed,Object? pattern = freezed,Object? condition = null,Object? price = freezed,Object? purchaseDate = freezed,Object? location = freezed,Object? isFavorite = null,Object? tags = freezed,Object? occasionTags = freezed,Object? itemImages = freezed,Object? wornCount = null,Object? lastWornAt = freezed,Object? createdAt = freezed,Object? updatedAt = freezed,}) {
  return _then(_ItemModel(
id: null == id ? _self.id : id // ignore: cast_nullable_to_non_nullable
as String,userId: null == userId ? _self.userId : userId // ignore: cast_nullable_to_non_nullable
as String,name: null == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String,description: freezed == description ? _self.description : description // ignore: cast_nullable_to_non_nullable
as String?,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as Category,colors: freezed == colors ? _self._colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,size: freezed == size ? _self.size : size // ignore: cast_nullable_to_non_nullable
as String?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,condition: null == condition ? _self.condition : condition // ignore: cast_nullable_to_non_nullable
as Condition,price: freezed == price ? _self.price : price // ignore: cast_nullable_to_non_nullable
as double?,purchaseDate: freezed == purchaseDate ? _self.purchaseDate : purchaseDate // ignore: cast_nullable_to_non_nullable
as DateTime?,location: freezed == location ? _self.location : location // ignore: cast_nullable_to_non_nullable
as String?,isFavorite: null == isFavorite ? _self.isFavorite : isFavorite // ignore: cast_nullable_to_non_nullable
as bool,tags: freezed == tags ? _self._tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,occasionTags: freezed == occasionTags ? _self._occasionTags : occasionTags // ignore: cast_nullable_to_non_nullable
as List<String>?,itemImages: freezed == itemImages ? _self._itemImages : itemImages // ignore: cast_nullable_to_non_nullable
as List<ItemImage>?,wornCount: null == wornCount ? _self.wornCount : wornCount // ignore: cast_nullable_to_non_nullable
as int,lastWornAt: freezed == lastWornAt ? _self.lastWornAt : lastWornAt // ignore: cast_nullable_to_non_nullable
as DateTime?,createdAt: freezed == createdAt ? _self.createdAt : createdAt // ignore: cast_nullable_to_non_nullable
as DateTime?,updatedAt: freezed == updatedAt ? _self.updatedAt : updatedAt // ignore: cast_nullable_to_non_nullable
as DateTime?,
  ));
}


}


/// @nodoc
mixin _$ItemImage {

 String get id; String get url;/// Durable bucket key. The API serves short-lived presigned URLs
/// materialized from this key at read time; keeping it lets clients
/// re-mint a fresh URL when the cached one expires (see
/// AppImage's remint fallback).
@JsonKey(name: 'storage_path') String? get storagePath;@JsonKey(name: 'is_primary') bool get isPrimary; int? get width; int? get height; String? get blurhash;
/// Create a copy of ItemImage
/// with the given fields replaced by the non-null parameter values.
@JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
$ItemImageCopyWith<ItemImage> get copyWith => _$ItemImageCopyWithImpl<ItemImage>(this as ItemImage, _$identity);

  /// Serializes this ItemImage to a JSON map.
  Map<String, dynamic> toJson();


@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is ItemImage&&(identical(other.id, id) || other.id == id)&&(identical(other.url, url) || other.url == url)&&(identical(other.storagePath, storagePath) || other.storagePath == storagePath)&&(identical(other.isPrimary, isPrimary) || other.isPrimary == isPrimary)&&(identical(other.width, width) || other.width == width)&&(identical(other.height, height) || other.height == height)&&(identical(other.blurhash, blurhash) || other.blurhash == blurhash));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,id,url,storagePath,isPrimary,width,height,blurhash);

@override
String toString() {
  return 'ItemImage(id: $id, url: $url, storagePath: $storagePath, isPrimary: $isPrimary, width: $width, height: $height, blurhash: $blurhash)';
}


}

/// @nodoc
abstract mixin class $ItemImageCopyWith<$Res>  {
  factory $ItemImageCopyWith(ItemImage value, $Res Function(ItemImage) _then) = _$ItemImageCopyWithImpl;
@useResult
$Res call({
 String id, String url,@JsonKey(name: 'storage_path') String? storagePath,@JsonKey(name: 'is_primary') bool isPrimary, int? width, int? height, String? blurhash
});




}
/// @nodoc
class _$ItemImageCopyWithImpl<$Res>
    implements $ItemImageCopyWith<$Res> {
  _$ItemImageCopyWithImpl(this._self, this._then);

  final ItemImage _self;
  final $Res Function(ItemImage) _then;

/// Create a copy of ItemImage
/// with the given fields replaced by the non-null parameter values.
@pragma('vm:prefer-inline') @override $Res call({Object? id = null,Object? url = null,Object? storagePath = freezed,Object? isPrimary = null,Object? width = freezed,Object? height = freezed,Object? blurhash = freezed,}) {
  return _then(_self.copyWith(
id: null == id ? _self.id : id // ignore: cast_nullable_to_non_nullable
as String,url: null == url ? _self.url : url // ignore: cast_nullable_to_non_nullable
as String,storagePath: freezed == storagePath ? _self.storagePath : storagePath // ignore: cast_nullable_to_non_nullable
as String?,isPrimary: null == isPrimary ? _self.isPrimary : isPrimary // ignore: cast_nullable_to_non_nullable
as bool,width: freezed == width ? _self.width : width // ignore: cast_nullable_to_non_nullable
as int?,height: freezed == height ? _self.height : height // ignore: cast_nullable_to_non_nullable
as int?,blurhash: freezed == blurhash ? _self.blurhash : blurhash // ignore: cast_nullable_to_non_nullable
as String?,
  ));
}

}


/// Adds pattern-matching-related methods to [ItemImage].
extension ItemImagePatterns on ItemImage {
/// A variant of `map` that fallback to returning `orElse`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeMap<TResult extends Object?>(TResult Function( _ItemImage value)?  $default,{required TResult orElse(),}){
final _that = this;
switch (_that) {
case _ItemImage() when $default != null:
return $default(_that);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// Callbacks receives the raw object, upcasted.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case final Subclass2 value:
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult map<TResult extends Object?>(TResult Function( _ItemImage value)  $default,){
final _that = this;
switch (_that) {
case _ItemImage():
return $default(_that);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `map` that fallback to returning `null`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? mapOrNull<TResult extends Object?>(TResult? Function( _ItemImage value)?  $default,){
final _that = this;
switch (_that) {
case _ItemImage() when $default != null:
return $default(_that);case _:
  return null;

}
}
/// A variant of `when` that fallback to an `orElse` callback.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeWhen<TResult extends Object?>(TResult Function( String id,  String url, @JsonKey(name: 'storage_path')  String? storagePath, @JsonKey(name: 'is_primary')  bool isPrimary,  int? width,  int? height,  String? blurhash)?  $default,{required TResult orElse(),}) {final _that = this;
switch (_that) {
case _ItemImage() when $default != null:
return $default(_that.id,_that.url,_that.storagePath,_that.isPrimary,_that.width,_that.height,_that.blurhash);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// As opposed to `map`, this offers destructuring.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case Subclass2(:final field2):
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult when<TResult extends Object?>(TResult Function( String id,  String url, @JsonKey(name: 'storage_path')  String? storagePath, @JsonKey(name: 'is_primary')  bool isPrimary,  int? width,  int? height,  String? blurhash)  $default,) {final _that = this;
switch (_that) {
case _ItemImage():
return $default(_that.id,_that.url,_that.storagePath,_that.isPrimary,_that.width,_that.height,_that.blurhash);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `when` that fallback to returning `null`
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? whenOrNull<TResult extends Object?>(TResult? Function( String id,  String url, @JsonKey(name: 'storage_path')  String? storagePath, @JsonKey(name: 'is_primary')  bool isPrimary,  int? width,  int? height,  String? blurhash)?  $default,) {final _that = this;
switch (_that) {
case _ItemImage() when $default != null:
return $default(_that.id,_that.url,_that.storagePath,_that.isPrimary,_that.width,_that.height,_that.blurhash);case _:
  return null;

}
}

}

/// @nodoc
@JsonSerializable()

class _ItemImage implements ItemImage {
  const _ItemImage({required this.id, required this.url, @JsonKey(name: 'storage_path') this.storagePath, @JsonKey(name: 'is_primary') this.isPrimary = false, this.width, this.height, this.blurhash});
  factory _ItemImage.fromJson(Map<String, dynamic> json) => _$ItemImageFromJson(json);

@override final  String id;
@override final  String url;
/// Durable bucket key. The API serves short-lived presigned URLs
/// materialized from this key at read time; keeping it lets clients
/// re-mint a fresh URL when the cached one expires (see
/// AppImage's remint fallback).
@override@JsonKey(name: 'storage_path') final  String? storagePath;
@override@JsonKey(name: 'is_primary') final  bool isPrimary;
@override final  int? width;
@override final  int? height;
@override final  String? blurhash;

/// Create a copy of ItemImage
/// with the given fields replaced by the non-null parameter values.
@override @JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
_$ItemImageCopyWith<_ItemImage> get copyWith => __$ItemImageCopyWithImpl<_ItemImage>(this, _$identity);

@override
Map<String, dynamic> toJson() {
  return _$ItemImageToJson(this, );
}

@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is _ItemImage&&(identical(other.id, id) || other.id == id)&&(identical(other.url, url) || other.url == url)&&(identical(other.storagePath, storagePath) || other.storagePath == storagePath)&&(identical(other.isPrimary, isPrimary) || other.isPrimary == isPrimary)&&(identical(other.width, width) || other.width == width)&&(identical(other.height, height) || other.height == height)&&(identical(other.blurhash, blurhash) || other.blurhash == blurhash));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,id,url,storagePath,isPrimary,width,height,blurhash);

@override
String toString() {
  return 'ItemImage(id: $id, url: $url, storagePath: $storagePath, isPrimary: $isPrimary, width: $width, height: $height, blurhash: $blurhash)';
}


}

/// @nodoc
abstract mixin class _$ItemImageCopyWith<$Res> implements $ItemImageCopyWith<$Res> {
  factory _$ItemImageCopyWith(_ItemImage value, $Res Function(_ItemImage) _then) = __$ItemImageCopyWithImpl;
@override @useResult
$Res call({
 String id, String url,@JsonKey(name: 'storage_path') String? storagePath,@JsonKey(name: 'is_primary') bool isPrimary, int? width, int? height, String? blurhash
});




}
/// @nodoc
class __$ItemImageCopyWithImpl<$Res>
    implements _$ItemImageCopyWith<$Res> {
  __$ItemImageCopyWithImpl(this._self, this._then);

  final _ItemImage _self;
  final $Res Function(_ItemImage) _then;

/// Create a copy of ItemImage
/// with the given fields replaced by the non-null parameter values.
@override @pragma('vm:prefer-inline') $Res call({Object? id = null,Object? url = null,Object? storagePath = freezed,Object? isPrimary = null,Object? width = freezed,Object? height = freezed,Object? blurhash = freezed,}) {
  return _then(_ItemImage(
id: null == id ? _self.id : id // ignore: cast_nullable_to_non_nullable
as String,url: null == url ? _self.url : url // ignore: cast_nullable_to_non_nullable
as String,storagePath: freezed == storagePath ? _self.storagePath : storagePath // ignore: cast_nullable_to_non_nullable
as String?,isPrimary: null == isPrimary ? _self.isPrimary : isPrimary // ignore: cast_nullable_to_non_nullable
as bool,width: freezed == width ? _self.width : width // ignore: cast_nullable_to_non_nullable
as int?,height: freezed == height ? _self.height : height // ignore: cast_nullable_to_non_nullable
as int?,blurhash: freezed == blurhash ? _self.blurhash : blurhash // ignore: cast_nullable_to_non_nullable
as String?,
  ));
}


}


/// @nodoc
mixin _$CreateItemRequest {

 String get name; String? get description; Category get category; List<String>? get colors; String? get brand; String? get size; String? get material; String? get pattern; Condition get condition; double? get price;@JsonKey(name: 'purchase_date') DateTime? get purchaseDate; String? get location; List<String>? get tags;@JsonKey(name: 'occasion_tags') List<String>? get occasionTags;
/// Create a copy of CreateItemRequest
/// with the given fields replaced by the non-null parameter values.
@JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
$CreateItemRequestCopyWith<CreateItemRequest> get copyWith => _$CreateItemRequestCopyWithImpl<CreateItemRequest>(this as CreateItemRequest, _$identity);

  /// Serializes this CreateItemRequest to a JSON map.
  Map<String, dynamic> toJson();


@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is CreateItemRequest&&(identical(other.name, name) || other.name == name)&&(identical(other.description, description) || other.description == description)&&(identical(other.category, category) || other.category == category)&&const DeepCollectionEquality().equals(other.colors, colors)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.size, size) || other.size == size)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.condition, condition) || other.condition == condition)&&(identical(other.price, price) || other.price == price)&&(identical(other.purchaseDate, purchaseDate) || other.purchaseDate == purchaseDate)&&(identical(other.location, location) || other.location == location)&&const DeepCollectionEquality().equals(other.tags, tags)&&const DeepCollectionEquality().equals(other.occasionTags, occasionTags));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,name,description,category,const DeepCollectionEquality().hash(colors),brand,size,material,pattern,condition,price,purchaseDate,location,const DeepCollectionEquality().hash(tags),const DeepCollectionEquality().hash(occasionTags));

@override
String toString() {
  return 'CreateItemRequest(name: $name, description: $description, category: $category, colors: $colors, brand: $brand, size: $size, material: $material, pattern: $pattern, condition: $condition, price: $price, purchaseDate: $purchaseDate, location: $location, tags: $tags, occasionTags: $occasionTags)';
}


}

/// @nodoc
abstract mixin class $CreateItemRequestCopyWith<$Res>  {
  factory $CreateItemRequestCopyWith(CreateItemRequest value, $Res Function(CreateItemRequest) _then) = _$CreateItemRequestCopyWithImpl;
@useResult
$Res call({
 String name, String? description, Category category, List<String>? colors, String? brand, String? size, String? material, String? pattern, Condition condition, double? price,@JsonKey(name: 'purchase_date') DateTime? purchaseDate, String? location, List<String>? tags,@JsonKey(name: 'occasion_tags') List<String>? occasionTags
});




}
/// @nodoc
class _$CreateItemRequestCopyWithImpl<$Res>
    implements $CreateItemRequestCopyWith<$Res> {
  _$CreateItemRequestCopyWithImpl(this._self, this._then);

  final CreateItemRequest _self;
  final $Res Function(CreateItemRequest) _then;

/// Create a copy of CreateItemRequest
/// with the given fields replaced by the non-null parameter values.
@pragma('vm:prefer-inline') @override $Res call({Object? name = null,Object? description = freezed,Object? category = null,Object? colors = freezed,Object? brand = freezed,Object? size = freezed,Object? material = freezed,Object? pattern = freezed,Object? condition = null,Object? price = freezed,Object? purchaseDate = freezed,Object? location = freezed,Object? tags = freezed,Object? occasionTags = freezed,}) {
  return _then(_self.copyWith(
name: null == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String,description: freezed == description ? _self.description : description // ignore: cast_nullable_to_non_nullable
as String?,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as Category,colors: freezed == colors ? _self.colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,size: freezed == size ? _self.size : size // ignore: cast_nullable_to_non_nullable
as String?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,condition: null == condition ? _self.condition : condition // ignore: cast_nullable_to_non_nullable
as Condition,price: freezed == price ? _self.price : price // ignore: cast_nullable_to_non_nullable
as double?,purchaseDate: freezed == purchaseDate ? _self.purchaseDate : purchaseDate // ignore: cast_nullable_to_non_nullable
as DateTime?,location: freezed == location ? _self.location : location // ignore: cast_nullable_to_non_nullable
as String?,tags: freezed == tags ? _self.tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,occasionTags: freezed == occasionTags ? _self.occasionTags : occasionTags // ignore: cast_nullable_to_non_nullable
as List<String>?,
  ));
}

}


/// Adds pattern-matching-related methods to [CreateItemRequest].
extension CreateItemRequestPatterns on CreateItemRequest {
/// A variant of `map` that fallback to returning `orElse`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeMap<TResult extends Object?>(TResult Function( _CreateItemRequest value)?  $default,{required TResult orElse(),}){
final _that = this;
switch (_that) {
case _CreateItemRequest() when $default != null:
return $default(_that);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// Callbacks receives the raw object, upcasted.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case final Subclass2 value:
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult map<TResult extends Object?>(TResult Function( _CreateItemRequest value)  $default,){
final _that = this;
switch (_that) {
case _CreateItemRequest():
return $default(_that);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `map` that fallback to returning `null`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? mapOrNull<TResult extends Object?>(TResult? Function( _CreateItemRequest value)?  $default,){
final _that = this;
switch (_that) {
case _CreateItemRequest() when $default != null:
return $default(_that);case _:
  return null;

}
}
/// A variant of `when` that fallback to an `orElse` callback.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeWhen<TResult extends Object?>(TResult Function( String name,  String? description,  Category category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition condition,  double? price, @JsonKey(name: 'purchase_date')  DateTime? purchaseDate,  String? location,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags)?  $default,{required TResult orElse(),}) {final _that = this;
switch (_that) {
case _CreateItemRequest() when $default != null:
return $default(_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.tags,_that.occasionTags);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// As opposed to `map`, this offers destructuring.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case Subclass2(:final field2):
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult when<TResult extends Object?>(TResult Function( String name,  String? description,  Category category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition condition,  double? price, @JsonKey(name: 'purchase_date')  DateTime? purchaseDate,  String? location,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags)  $default,) {final _that = this;
switch (_that) {
case _CreateItemRequest():
return $default(_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.tags,_that.occasionTags);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `when` that fallback to returning `null`
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? whenOrNull<TResult extends Object?>(TResult? Function( String name,  String? description,  Category category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition condition,  double? price, @JsonKey(name: 'purchase_date')  DateTime? purchaseDate,  String? location,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags)?  $default,) {final _that = this;
switch (_that) {
case _CreateItemRequest() when $default != null:
return $default(_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.tags,_that.occasionTags);case _:
  return null;

}
}

}

/// @nodoc
@JsonSerializable()

class _CreateItemRequest implements CreateItemRequest {
  const _CreateItemRequest({required this.name, this.description, required this.category, final  List<String>? colors, this.brand, this.size, this.material, this.pattern, this.condition = Condition.clean, this.price, @JsonKey(name: 'purchase_date') this.purchaseDate, this.location, final  List<String>? tags, @JsonKey(name: 'occasion_tags') final  List<String>? occasionTags}): _colors = colors,_tags = tags,_occasionTags = occasionTags;
  factory _CreateItemRequest.fromJson(Map<String, dynamic> json) => _$CreateItemRequestFromJson(json);

@override final  String name;
@override final  String? description;
@override final  Category category;
 final  List<String>? _colors;
@override List<String>? get colors {
  final value = _colors;
  if (value == null) return null;
  if (_colors is EqualUnmodifiableListView) return _colors;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

@override final  String? brand;
@override final  String? size;
@override final  String? material;
@override final  String? pattern;
@override@JsonKey() final  Condition condition;
@override final  double? price;
@override@JsonKey(name: 'purchase_date') final  DateTime? purchaseDate;
@override final  String? location;
 final  List<String>? _tags;
@override List<String>? get tags {
  final value = _tags;
  if (value == null) return null;
  if (_tags is EqualUnmodifiableListView) return _tags;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

 final  List<String>? _occasionTags;
@override@JsonKey(name: 'occasion_tags') List<String>? get occasionTags {
  final value = _occasionTags;
  if (value == null) return null;
  if (_occasionTags is EqualUnmodifiableListView) return _occasionTags;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}


/// Create a copy of CreateItemRequest
/// with the given fields replaced by the non-null parameter values.
@override @JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
_$CreateItemRequestCopyWith<_CreateItemRequest> get copyWith => __$CreateItemRequestCopyWithImpl<_CreateItemRequest>(this, _$identity);

@override
Map<String, dynamic> toJson() {
  return _$CreateItemRequestToJson(this, );
}

@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is _CreateItemRequest&&(identical(other.name, name) || other.name == name)&&(identical(other.description, description) || other.description == description)&&(identical(other.category, category) || other.category == category)&&const DeepCollectionEquality().equals(other._colors, _colors)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.size, size) || other.size == size)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.condition, condition) || other.condition == condition)&&(identical(other.price, price) || other.price == price)&&(identical(other.purchaseDate, purchaseDate) || other.purchaseDate == purchaseDate)&&(identical(other.location, location) || other.location == location)&&const DeepCollectionEquality().equals(other._tags, _tags)&&const DeepCollectionEquality().equals(other._occasionTags, _occasionTags));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,name,description,category,const DeepCollectionEquality().hash(_colors),brand,size,material,pattern,condition,price,purchaseDate,location,const DeepCollectionEquality().hash(_tags),const DeepCollectionEquality().hash(_occasionTags));

@override
String toString() {
  return 'CreateItemRequest(name: $name, description: $description, category: $category, colors: $colors, brand: $brand, size: $size, material: $material, pattern: $pattern, condition: $condition, price: $price, purchaseDate: $purchaseDate, location: $location, tags: $tags, occasionTags: $occasionTags)';
}


}

/// @nodoc
abstract mixin class _$CreateItemRequestCopyWith<$Res> implements $CreateItemRequestCopyWith<$Res> {
  factory _$CreateItemRequestCopyWith(_CreateItemRequest value, $Res Function(_CreateItemRequest) _then) = __$CreateItemRequestCopyWithImpl;
@override @useResult
$Res call({
 String name, String? description, Category category, List<String>? colors, String? brand, String? size, String? material, String? pattern, Condition condition, double? price,@JsonKey(name: 'purchase_date') DateTime? purchaseDate, String? location, List<String>? tags,@JsonKey(name: 'occasion_tags') List<String>? occasionTags
});




}
/// @nodoc
class __$CreateItemRequestCopyWithImpl<$Res>
    implements _$CreateItemRequestCopyWith<$Res> {
  __$CreateItemRequestCopyWithImpl(this._self, this._then);

  final _CreateItemRequest _self;
  final $Res Function(_CreateItemRequest) _then;

/// Create a copy of CreateItemRequest
/// with the given fields replaced by the non-null parameter values.
@override @pragma('vm:prefer-inline') $Res call({Object? name = null,Object? description = freezed,Object? category = null,Object? colors = freezed,Object? brand = freezed,Object? size = freezed,Object? material = freezed,Object? pattern = freezed,Object? condition = null,Object? price = freezed,Object? purchaseDate = freezed,Object? location = freezed,Object? tags = freezed,Object? occasionTags = freezed,}) {
  return _then(_CreateItemRequest(
name: null == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String,description: freezed == description ? _self.description : description // ignore: cast_nullable_to_non_nullable
as String?,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as Category,colors: freezed == colors ? _self._colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,size: freezed == size ? _self.size : size // ignore: cast_nullable_to_non_nullable
as String?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,condition: null == condition ? _self.condition : condition // ignore: cast_nullable_to_non_nullable
as Condition,price: freezed == price ? _self.price : price // ignore: cast_nullable_to_non_nullable
as double?,purchaseDate: freezed == purchaseDate ? _self.purchaseDate : purchaseDate // ignore: cast_nullable_to_non_nullable
as DateTime?,location: freezed == location ? _self.location : location // ignore: cast_nullable_to_non_nullable
as String?,tags: freezed == tags ? _self._tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,occasionTags: freezed == occasionTags ? _self._occasionTags : occasionTags // ignore: cast_nullable_to_non_nullable
as List<String>?,
  ));
}


}


/// @nodoc
mixin _$UpdateItemRequest {

 String? get name; String? get description; Category? get category; List<String>? get colors; String? get brand; String? get size; String? get material; String? get pattern; Condition? get condition; double? get price; DateTime? get purchaseDate; String? get location; List<String>? get tags;@JsonKey(name: 'occasion_tags') List<String>? get occasionTags;
/// Create a copy of UpdateItemRequest
/// with the given fields replaced by the non-null parameter values.
@JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
$UpdateItemRequestCopyWith<UpdateItemRequest> get copyWith => _$UpdateItemRequestCopyWithImpl<UpdateItemRequest>(this as UpdateItemRequest, _$identity);

  /// Serializes this UpdateItemRequest to a JSON map.
  Map<String, dynamic> toJson();


@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is UpdateItemRequest&&(identical(other.name, name) || other.name == name)&&(identical(other.description, description) || other.description == description)&&(identical(other.category, category) || other.category == category)&&const DeepCollectionEquality().equals(other.colors, colors)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.size, size) || other.size == size)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.condition, condition) || other.condition == condition)&&(identical(other.price, price) || other.price == price)&&(identical(other.purchaseDate, purchaseDate) || other.purchaseDate == purchaseDate)&&(identical(other.location, location) || other.location == location)&&const DeepCollectionEquality().equals(other.tags, tags)&&const DeepCollectionEquality().equals(other.occasionTags, occasionTags));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,name,description,category,const DeepCollectionEquality().hash(colors),brand,size,material,pattern,condition,price,purchaseDate,location,const DeepCollectionEquality().hash(tags),const DeepCollectionEquality().hash(occasionTags));

@override
String toString() {
  return 'UpdateItemRequest(name: $name, description: $description, category: $category, colors: $colors, brand: $brand, size: $size, material: $material, pattern: $pattern, condition: $condition, price: $price, purchaseDate: $purchaseDate, location: $location, tags: $tags, occasionTags: $occasionTags)';
}


}

/// @nodoc
abstract mixin class $UpdateItemRequestCopyWith<$Res>  {
  factory $UpdateItemRequestCopyWith(UpdateItemRequest value, $Res Function(UpdateItemRequest) _then) = _$UpdateItemRequestCopyWithImpl;
@useResult
$Res call({
 String? name, String? description, Category? category, List<String>? colors, String? brand, String? size, String? material, String? pattern, Condition? condition, double? price, DateTime? purchaseDate, String? location, List<String>? tags,@JsonKey(name: 'occasion_tags') List<String>? occasionTags
});




}
/// @nodoc
class _$UpdateItemRequestCopyWithImpl<$Res>
    implements $UpdateItemRequestCopyWith<$Res> {
  _$UpdateItemRequestCopyWithImpl(this._self, this._then);

  final UpdateItemRequest _self;
  final $Res Function(UpdateItemRequest) _then;

/// Create a copy of UpdateItemRequest
/// with the given fields replaced by the non-null parameter values.
@pragma('vm:prefer-inline') @override $Res call({Object? name = freezed,Object? description = freezed,Object? category = freezed,Object? colors = freezed,Object? brand = freezed,Object? size = freezed,Object? material = freezed,Object? pattern = freezed,Object? condition = freezed,Object? price = freezed,Object? purchaseDate = freezed,Object? location = freezed,Object? tags = freezed,Object? occasionTags = freezed,}) {
  return _then(_self.copyWith(
name: freezed == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String?,description: freezed == description ? _self.description : description // ignore: cast_nullable_to_non_nullable
as String?,category: freezed == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as Category?,colors: freezed == colors ? _self.colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,size: freezed == size ? _self.size : size // ignore: cast_nullable_to_non_nullable
as String?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,condition: freezed == condition ? _self.condition : condition // ignore: cast_nullable_to_non_nullable
as Condition?,price: freezed == price ? _self.price : price // ignore: cast_nullable_to_non_nullable
as double?,purchaseDate: freezed == purchaseDate ? _self.purchaseDate : purchaseDate // ignore: cast_nullable_to_non_nullable
as DateTime?,location: freezed == location ? _self.location : location // ignore: cast_nullable_to_non_nullable
as String?,tags: freezed == tags ? _self.tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,occasionTags: freezed == occasionTags ? _self.occasionTags : occasionTags // ignore: cast_nullable_to_non_nullable
as List<String>?,
  ));
}

}


/// Adds pattern-matching-related methods to [UpdateItemRequest].
extension UpdateItemRequestPatterns on UpdateItemRequest {
/// A variant of `map` that fallback to returning `orElse`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeMap<TResult extends Object?>(TResult Function( _UpdateItemRequest value)?  $default,{required TResult orElse(),}){
final _that = this;
switch (_that) {
case _UpdateItemRequest() when $default != null:
return $default(_that);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// Callbacks receives the raw object, upcasted.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case final Subclass2 value:
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult map<TResult extends Object?>(TResult Function( _UpdateItemRequest value)  $default,){
final _that = this;
switch (_that) {
case _UpdateItemRequest():
return $default(_that);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `map` that fallback to returning `null`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? mapOrNull<TResult extends Object?>(TResult? Function( _UpdateItemRequest value)?  $default,){
final _that = this;
switch (_that) {
case _UpdateItemRequest() when $default != null:
return $default(_that);case _:
  return null;

}
}
/// A variant of `when` that fallback to an `orElse` callback.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeWhen<TResult extends Object?>(TResult Function( String? name,  String? description,  Category? category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition? condition,  double? price,  DateTime? purchaseDate,  String? location,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags)?  $default,{required TResult orElse(),}) {final _that = this;
switch (_that) {
case _UpdateItemRequest() when $default != null:
return $default(_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.tags,_that.occasionTags);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// As opposed to `map`, this offers destructuring.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case Subclass2(:final field2):
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult when<TResult extends Object?>(TResult Function( String? name,  String? description,  Category? category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition? condition,  double? price,  DateTime? purchaseDate,  String? location,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags)  $default,) {final _that = this;
switch (_that) {
case _UpdateItemRequest():
return $default(_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.tags,_that.occasionTags);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `when` that fallback to returning `null`
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? whenOrNull<TResult extends Object?>(TResult? Function( String? name,  String? description,  Category? category,  List<String>? colors,  String? brand,  String? size,  String? material,  String? pattern,  Condition? condition,  double? price,  DateTime? purchaseDate,  String? location,  List<String>? tags, @JsonKey(name: 'occasion_tags')  List<String>? occasionTags)?  $default,) {final _that = this;
switch (_that) {
case _UpdateItemRequest() when $default != null:
return $default(_that.name,_that.description,_that.category,_that.colors,_that.brand,_that.size,_that.material,_that.pattern,_that.condition,_that.price,_that.purchaseDate,_that.location,_that.tags,_that.occasionTags);case _:
  return null;

}
}

}

/// @nodoc
@JsonSerializable()

class _UpdateItemRequest implements UpdateItemRequest {
  const _UpdateItemRequest({this.name, this.description, this.category, final  List<String>? colors, this.brand, this.size, this.material, this.pattern, this.condition, this.price, this.purchaseDate, this.location, final  List<String>? tags, @JsonKey(name: 'occasion_tags') final  List<String>? occasionTags}): _colors = colors,_tags = tags,_occasionTags = occasionTags;
  factory _UpdateItemRequest.fromJson(Map<String, dynamic> json) => _$UpdateItemRequestFromJson(json);

@override final  String? name;
@override final  String? description;
@override final  Category? category;
 final  List<String>? _colors;
@override List<String>? get colors {
  final value = _colors;
  if (value == null) return null;
  if (_colors is EqualUnmodifiableListView) return _colors;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

@override final  String? brand;
@override final  String? size;
@override final  String? material;
@override final  String? pattern;
@override final  Condition? condition;
@override final  double? price;
@override final  DateTime? purchaseDate;
@override final  String? location;
 final  List<String>? _tags;
@override List<String>? get tags {
  final value = _tags;
  if (value == null) return null;
  if (_tags is EqualUnmodifiableListView) return _tags;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

 final  List<String>? _occasionTags;
@override@JsonKey(name: 'occasion_tags') List<String>? get occasionTags {
  final value = _occasionTags;
  if (value == null) return null;
  if (_occasionTags is EqualUnmodifiableListView) return _occasionTags;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}


/// Create a copy of UpdateItemRequest
/// with the given fields replaced by the non-null parameter values.
@override @JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
_$UpdateItemRequestCopyWith<_UpdateItemRequest> get copyWith => __$UpdateItemRequestCopyWithImpl<_UpdateItemRequest>(this, _$identity);

@override
Map<String, dynamic> toJson() {
  return _$UpdateItemRequestToJson(this, );
}

@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is _UpdateItemRequest&&(identical(other.name, name) || other.name == name)&&(identical(other.description, description) || other.description == description)&&(identical(other.category, category) || other.category == category)&&const DeepCollectionEquality().equals(other._colors, _colors)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.size, size) || other.size == size)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.condition, condition) || other.condition == condition)&&(identical(other.price, price) || other.price == price)&&(identical(other.purchaseDate, purchaseDate) || other.purchaseDate == purchaseDate)&&(identical(other.location, location) || other.location == location)&&const DeepCollectionEquality().equals(other._tags, _tags)&&const DeepCollectionEquality().equals(other._occasionTags, _occasionTags));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,name,description,category,const DeepCollectionEquality().hash(_colors),brand,size,material,pattern,condition,price,purchaseDate,location,const DeepCollectionEquality().hash(_tags),const DeepCollectionEquality().hash(_occasionTags));

@override
String toString() {
  return 'UpdateItemRequest(name: $name, description: $description, category: $category, colors: $colors, brand: $brand, size: $size, material: $material, pattern: $pattern, condition: $condition, price: $price, purchaseDate: $purchaseDate, location: $location, tags: $tags, occasionTags: $occasionTags)';
}


}

/// @nodoc
abstract mixin class _$UpdateItemRequestCopyWith<$Res> implements $UpdateItemRequestCopyWith<$Res> {
  factory _$UpdateItemRequestCopyWith(_UpdateItemRequest value, $Res Function(_UpdateItemRequest) _then) = __$UpdateItemRequestCopyWithImpl;
@override @useResult
$Res call({
 String? name, String? description, Category? category, List<String>? colors, String? brand, String? size, String? material, String? pattern, Condition? condition, double? price, DateTime? purchaseDate, String? location, List<String>? tags,@JsonKey(name: 'occasion_tags') List<String>? occasionTags
});




}
/// @nodoc
class __$UpdateItemRequestCopyWithImpl<$Res>
    implements _$UpdateItemRequestCopyWith<$Res> {
  __$UpdateItemRequestCopyWithImpl(this._self, this._then);

  final _UpdateItemRequest _self;
  final $Res Function(_UpdateItemRequest) _then;

/// Create a copy of UpdateItemRequest
/// with the given fields replaced by the non-null parameter values.
@override @pragma('vm:prefer-inline') $Res call({Object? name = freezed,Object? description = freezed,Object? category = freezed,Object? colors = freezed,Object? brand = freezed,Object? size = freezed,Object? material = freezed,Object? pattern = freezed,Object? condition = freezed,Object? price = freezed,Object? purchaseDate = freezed,Object? location = freezed,Object? tags = freezed,Object? occasionTags = freezed,}) {
  return _then(_UpdateItemRequest(
name: freezed == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String?,description: freezed == description ? _self.description : description // ignore: cast_nullable_to_non_nullable
as String?,category: freezed == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as Category?,colors: freezed == colors ? _self._colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,size: freezed == size ? _self.size : size // ignore: cast_nullable_to_non_nullable
as String?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,condition: freezed == condition ? _self.condition : condition // ignore: cast_nullable_to_non_nullable
as Condition?,price: freezed == price ? _self.price : price // ignore: cast_nullable_to_non_nullable
as double?,purchaseDate: freezed == purchaseDate ? _self.purchaseDate : purchaseDate // ignore: cast_nullable_to_non_nullable
as DateTime?,location: freezed == location ? _self.location : location // ignore: cast_nullable_to_non_nullable
as String?,tags: freezed == tags ? _self._tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,occasionTags: freezed == occasionTags ? _self._occasionTags : occasionTags // ignore: cast_nullable_to_non_nullable
as List<String>?,
  ));
}


}


/// @nodoc
mixin _$ItemsListResponse {

 List<ItemModel> get items; int get total; int get page; int get limit;@JsonKey(name: 'has_more') bool get hasMore;
/// Create a copy of ItemsListResponse
/// with the given fields replaced by the non-null parameter values.
@JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
$ItemsListResponseCopyWith<ItemsListResponse> get copyWith => _$ItemsListResponseCopyWithImpl<ItemsListResponse>(this as ItemsListResponse, _$identity);

  /// Serializes this ItemsListResponse to a JSON map.
  Map<String, dynamic> toJson();


@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is ItemsListResponse&&const DeepCollectionEquality().equals(other.items, items)&&(identical(other.total, total) || other.total == total)&&(identical(other.page, page) || other.page == page)&&(identical(other.limit, limit) || other.limit == limit)&&(identical(other.hasMore, hasMore) || other.hasMore == hasMore));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,const DeepCollectionEquality().hash(items),total,page,limit,hasMore);

@override
String toString() {
  return 'ItemsListResponse(items: $items, total: $total, page: $page, limit: $limit, hasMore: $hasMore)';
}


}

/// @nodoc
abstract mixin class $ItemsListResponseCopyWith<$Res>  {
  factory $ItemsListResponseCopyWith(ItemsListResponse value, $Res Function(ItemsListResponse) _then) = _$ItemsListResponseCopyWithImpl;
@useResult
$Res call({
 List<ItemModel> items, int total, int page, int limit,@JsonKey(name: 'has_more') bool hasMore
});




}
/// @nodoc
class _$ItemsListResponseCopyWithImpl<$Res>
    implements $ItemsListResponseCopyWith<$Res> {
  _$ItemsListResponseCopyWithImpl(this._self, this._then);

  final ItemsListResponse _self;
  final $Res Function(ItemsListResponse) _then;

/// Create a copy of ItemsListResponse
/// with the given fields replaced by the non-null parameter values.
@pragma('vm:prefer-inline') @override $Res call({Object? items = null,Object? total = null,Object? page = null,Object? limit = null,Object? hasMore = null,}) {
  return _then(_self.copyWith(
items: null == items ? _self.items : items // ignore: cast_nullable_to_non_nullable
as List<ItemModel>,total: null == total ? _self.total : total // ignore: cast_nullable_to_non_nullable
as int,page: null == page ? _self.page : page // ignore: cast_nullable_to_non_nullable
as int,limit: null == limit ? _self.limit : limit // ignore: cast_nullable_to_non_nullable
as int,hasMore: null == hasMore ? _self.hasMore : hasMore // ignore: cast_nullable_to_non_nullable
as bool,
  ));
}

}


/// Adds pattern-matching-related methods to [ItemsListResponse].
extension ItemsListResponsePatterns on ItemsListResponse {
/// A variant of `map` that fallback to returning `orElse`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeMap<TResult extends Object?>(TResult Function( _ItemsListResponse value)?  $default,{required TResult orElse(),}){
final _that = this;
switch (_that) {
case _ItemsListResponse() when $default != null:
return $default(_that);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// Callbacks receives the raw object, upcasted.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case final Subclass2 value:
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult map<TResult extends Object?>(TResult Function( _ItemsListResponse value)  $default,){
final _that = this;
switch (_that) {
case _ItemsListResponse():
return $default(_that);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `map` that fallback to returning `null`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? mapOrNull<TResult extends Object?>(TResult? Function( _ItemsListResponse value)?  $default,){
final _that = this;
switch (_that) {
case _ItemsListResponse() when $default != null:
return $default(_that);case _:
  return null;

}
}
/// A variant of `when` that fallback to an `orElse` callback.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeWhen<TResult extends Object?>(TResult Function( List<ItemModel> items,  int total,  int page,  int limit, @JsonKey(name: 'has_more')  bool hasMore)?  $default,{required TResult orElse(),}) {final _that = this;
switch (_that) {
case _ItemsListResponse() when $default != null:
return $default(_that.items,_that.total,_that.page,_that.limit,_that.hasMore);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// As opposed to `map`, this offers destructuring.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case Subclass2(:final field2):
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult when<TResult extends Object?>(TResult Function( List<ItemModel> items,  int total,  int page,  int limit, @JsonKey(name: 'has_more')  bool hasMore)  $default,) {final _that = this;
switch (_that) {
case _ItemsListResponse():
return $default(_that.items,_that.total,_that.page,_that.limit,_that.hasMore);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `when` that fallback to returning `null`
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? whenOrNull<TResult extends Object?>(TResult? Function( List<ItemModel> items,  int total,  int page,  int limit, @JsonKey(name: 'has_more')  bool hasMore)?  $default,) {final _that = this;
switch (_that) {
case _ItemsListResponse() when $default != null:
return $default(_that.items,_that.total,_that.page,_that.limit,_that.hasMore);case _:
  return null;

}
}

}

/// @nodoc
@JsonSerializable()

class _ItemsListResponse implements ItemsListResponse {
  const _ItemsListResponse({required final  List<ItemModel> items, required this.total, required this.page, required this.limit, @JsonKey(name: 'has_more') required this.hasMore}): _items = items;
  factory _ItemsListResponse.fromJson(Map<String, dynamic> json) => _$ItemsListResponseFromJson(json);

 final  List<ItemModel> _items;
@override List<ItemModel> get items {
  if (_items is EqualUnmodifiableListView) return _items;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(_items);
}

@override final  int total;
@override final  int page;
@override final  int limit;
@override@JsonKey(name: 'has_more') final  bool hasMore;

/// Create a copy of ItemsListResponse
/// with the given fields replaced by the non-null parameter values.
@override @JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
_$ItemsListResponseCopyWith<_ItemsListResponse> get copyWith => __$ItemsListResponseCopyWithImpl<_ItemsListResponse>(this, _$identity);

@override
Map<String, dynamic> toJson() {
  return _$ItemsListResponseToJson(this, );
}

@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is _ItemsListResponse&&const DeepCollectionEquality().equals(other._items, _items)&&(identical(other.total, total) || other.total == total)&&(identical(other.page, page) || other.page == page)&&(identical(other.limit, limit) || other.limit == limit)&&(identical(other.hasMore, hasMore) || other.hasMore == hasMore));
}

@JsonKey(includeFromJson: false, includeToJson: false)
@override
int get hashCode => Object.hash(runtimeType,const DeepCollectionEquality().hash(_items),total,page,limit,hasMore);

@override
String toString() {
  return 'ItemsListResponse(items: $items, total: $total, page: $page, limit: $limit, hasMore: $hasMore)';
}


}

/// @nodoc
abstract mixin class _$ItemsListResponseCopyWith<$Res> implements $ItemsListResponseCopyWith<$Res> {
  factory _$ItemsListResponseCopyWith(_ItemsListResponse value, $Res Function(_ItemsListResponse) _then) = __$ItemsListResponseCopyWithImpl;
@override @useResult
$Res call({
 List<ItemModel> items, int total, int page, int limit,@JsonKey(name: 'has_more') bool hasMore
});




}
/// @nodoc
class __$ItemsListResponseCopyWithImpl<$Res>
    implements _$ItemsListResponseCopyWith<$Res> {
  __$ItemsListResponseCopyWithImpl(this._self, this._then);

  final _ItemsListResponse _self;
  final $Res Function(_ItemsListResponse) _then;

/// Create a copy of ItemsListResponse
/// with the given fields replaced by the non-null parameter values.
@override @pragma('vm:prefer-inline') $Res call({Object? items = null,Object? total = null,Object? page = null,Object? limit = null,Object? hasMore = null,}) {
  return _then(_ItemsListResponse(
items: null == items ? _self._items : items // ignore: cast_nullable_to_non_nullable
as List<ItemModel>,total: null == total ? _self.total : total // ignore: cast_nullable_to_non_nullable
as int,page: null == page ? _self.page : page // ignore: cast_nullable_to_non_nullable
as int,limit: null == limit ? _self.limit : limit // ignore: cast_nullable_to_non_nullable
as int,hasMore: null == hasMore ? _self.hasMore : hasMore // ignore: cast_nullable_to_non_nullable
as bool,
  ));
}


}

/// @nodoc
mixin _$DetectedItemData {

 String get tempId; String get category;@JsonKey(name: 'sub_category') String? get subCategory; List<String>? get colors; String? get material; String? get pattern; String? get brand; double get confidence;@JsonKey(name: 'detailed_description') String? get detailedDescription;@JsonKey(name: 'person_id') String? get personId;@JsonKey(name: 'person_label') String? get personLabel;@JsonKey(name: 'is_current_user_person') bool get isCurrentUserPerson;@JsonKey(name: 'include_in_wardrobe') bool get includeInWardrobe; String get status;
/// Create a copy of DetectedItemData
/// with the given fields replaced by the non-null parameter values.
@JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
$DetectedItemDataCopyWith<DetectedItemData> get copyWith => _$DetectedItemDataCopyWithImpl<DetectedItemData>(this as DetectedItemData, _$identity);



@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is DetectedItemData&&(identical(other.tempId, tempId) || other.tempId == tempId)&&(identical(other.category, category) || other.category == category)&&(identical(other.subCategory, subCategory) || other.subCategory == subCategory)&&const DeepCollectionEquality().equals(other.colors, colors)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.confidence, confidence) || other.confidence == confidence)&&(identical(other.detailedDescription, detailedDescription) || other.detailedDescription == detailedDescription)&&(identical(other.personId, personId) || other.personId == personId)&&(identical(other.personLabel, personLabel) || other.personLabel == personLabel)&&(identical(other.isCurrentUserPerson, isCurrentUserPerson) || other.isCurrentUserPerson == isCurrentUserPerson)&&(identical(other.includeInWardrobe, includeInWardrobe) || other.includeInWardrobe == includeInWardrobe)&&(identical(other.status, status) || other.status == status));
}


@override
int get hashCode => Object.hash(runtimeType,tempId,category,subCategory,const DeepCollectionEquality().hash(colors),material,pattern,brand,confidence,detailedDescription,personId,personLabel,isCurrentUserPerson,includeInWardrobe,status);

@override
String toString() {
  return 'DetectedItemData(tempId: $tempId, category: $category, subCategory: $subCategory, colors: $colors, material: $material, pattern: $pattern, brand: $brand, confidence: $confidence, detailedDescription: $detailedDescription, personId: $personId, personLabel: $personLabel, isCurrentUserPerson: $isCurrentUserPerson, includeInWardrobe: $includeInWardrobe, status: $status)';
}


}

/// @nodoc
abstract mixin class $DetectedItemDataCopyWith<$Res>  {
  factory $DetectedItemDataCopyWith(DetectedItemData value, $Res Function(DetectedItemData) _then) = _$DetectedItemDataCopyWithImpl;
@useResult
$Res call({
 String tempId, String category,@JsonKey(name: 'sub_category') String? subCategory, List<String>? colors, String? material, String? pattern, String? brand, double confidence,@JsonKey(name: 'detailed_description') String? detailedDescription,@JsonKey(name: 'person_id') String? personId,@JsonKey(name: 'person_label') String? personLabel,@JsonKey(name: 'is_current_user_person') bool isCurrentUserPerson,@JsonKey(name: 'include_in_wardrobe') bool includeInWardrobe, String status
});




}
/// @nodoc
class _$DetectedItemDataCopyWithImpl<$Res>
    implements $DetectedItemDataCopyWith<$Res> {
  _$DetectedItemDataCopyWithImpl(this._self, this._then);

  final DetectedItemData _self;
  final $Res Function(DetectedItemData) _then;

/// Create a copy of DetectedItemData
/// with the given fields replaced by the non-null parameter values.
@pragma('vm:prefer-inline') @override $Res call({Object? tempId = null,Object? category = null,Object? subCategory = freezed,Object? colors = freezed,Object? material = freezed,Object? pattern = freezed,Object? brand = freezed,Object? confidence = null,Object? detailedDescription = freezed,Object? personId = freezed,Object? personLabel = freezed,Object? isCurrentUserPerson = null,Object? includeInWardrobe = null,Object? status = null,}) {
  return _then(_self.copyWith(
tempId: null == tempId ? _self.tempId : tempId // ignore: cast_nullable_to_non_nullable
as String,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as String,subCategory: freezed == subCategory ? _self.subCategory : subCategory // ignore: cast_nullable_to_non_nullable
as String?,colors: freezed == colors ? _self.colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,confidence: null == confidence ? _self.confidence : confidence // ignore: cast_nullable_to_non_nullable
as double,detailedDescription: freezed == detailedDescription ? _self.detailedDescription : detailedDescription // ignore: cast_nullable_to_non_nullable
as String?,personId: freezed == personId ? _self.personId : personId // ignore: cast_nullable_to_non_nullable
as String?,personLabel: freezed == personLabel ? _self.personLabel : personLabel // ignore: cast_nullable_to_non_nullable
as String?,isCurrentUserPerson: null == isCurrentUserPerson ? _self.isCurrentUserPerson : isCurrentUserPerson // ignore: cast_nullable_to_non_nullable
as bool,includeInWardrobe: null == includeInWardrobe ? _self.includeInWardrobe : includeInWardrobe // ignore: cast_nullable_to_non_nullable
as bool,status: null == status ? _self.status : status // ignore: cast_nullable_to_non_nullable
as String,
  ));
}

}


/// Adds pattern-matching-related methods to [DetectedItemData].
extension DetectedItemDataPatterns on DetectedItemData {
/// A variant of `map` that fallback to returning `orElse`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeMap<TResult extends Object?>(TResult Function( _DetectedItemData value)?  $default,{required TResult orElse(),}){
final _that = this;
switch (_that) {
case _DetectedItemData() when $default != null:
return $default(_that);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// Callbacks receives the raw object, upcasted.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case final Subclass2 value:
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult map<TResult extends Object?>(TResult Function( _DetectedItemData value)  $default,){
final _that = this;
switch (_that) {
case _DetectedItemData():
return $default(_that);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `map` that fallback to returning `null`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? mapOrNull<TResult extends Object?>(TResult? Function( _DetectedItemData value)?  $default,){
final _that = this;
switch (_that) {
case _DetectedItemData() when $default != null:
return $default(_that);case _:
  return null;

}
}
/// A variant of `when` that fallback to an `orElse` callback.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeWhen<TResult extends Object?>(TResult Function( String tempId,  String category, @JsonKey(name: 'sub_category')  String? subCategory,  List<String>? colors,  String? material,  String? pattern,  String? brand,  double confidence, @JsonKey(name: 'detailed_description')  String? detailedDescription, @JsonKey(name: 'person_id')  String? personId, @JsonKey(name: 'person_label')  String? personLabel, @JsonKey(name: 'is_current_user_person')  bool isCurrentUserPerson, @JsonKey(name: 'include_in_wardrobe')  bool includeInWardrobe,  String status)?  $default,{required TResult orElse(),}) {final _that = this;
switch (_that) {
case _DetectedItemData() when $default != null:
return $default(_that.tempId,_that.category,_that.subCategory,_that.colors,_that.material,_that.pattern,_that.brand,_that.confidence,_that.detailedDescription,_that.personId,_that.personLabel,_that.isCurrentUserPerson,_that.includeInWardrobe,_that.status);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// As opposed to `map`, this offers destructuring.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case Subclass2(:final field2):
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult when<TResult extends Object?>(TResult Function( String tempId,  String category, @JsonKey(name: 'sub_category')  String? subCategory,  List<String>? colors,  String? material,  String? pattern,  String? brand,  double confidence, @JsonKey(name: 'detailed_description')  String? detailedDescription, @JsonKey(name: 'person_id')  String? personId, @JsonKey(name: 'person_label')  String? personLabel, @JsonKey(name: 'is_current_user_person')  bool isCurrentUserPerson, @JsonKey(name: 'include_in_wardrobe')  bool includeInWardrobe,  String status)  $default,) {final _that = this;
switch (_that) {
case _DetectedItemData():
return $default(_that.tempId,_that.category,_that.subCategory,_that.colors,_that.material,_that.pattern,_that.brand,_that.confidence,_that.detailedDescription,_that.personId,_that.personLabel,_that.isCurrentUserPerson,_that.includeInWardrobe,_that.status);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `when` that fallback to returning `null`
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? whenOrNull<TResult extends Object?>(TResult? Function( String tempId,  String category, @JsonKey(name: 'sub_category')  String? subCategory,  List<String>? colors,  String? material,  String? pattern,  String? brand,  double confidence, @JsonKey(name: 'detailed_description')  String? detailedDescription, @JsonKey(name: 'person_id')  String? personId, @JsonKey(name: 'person_label')  String? personLabel, @JsonKey(name: 'is_current_user_person')  bool isCurrentUserPerson, @JsonKey(name: 'include_in_wardrobe')  bool includeInWardrobe,  String status)?  $default,) {final _that = this;
switch (_that) {
case _DetectedItemData() when $default != null:
return $default(_that.tempId,_that.category,_that.subCategory,_that.colors,_that.material,_that.pattern,_that.brand,_that.confidence,_that.detailedDescription,_that.personId,_that.personLabel,_that.isCurrentUserPerson,_that.includeInWardrobe,_that.status);case _:
  return null;

}
}

}

/// @nodoc


class _DetectedItemData implements DetectedItemData {
  const _DetectedItemData({required this.tempId, required this.category, @JsonKey(name: 'sub_category') this.subCategory, final  List<String>? colors, this.material, this.pattern, this.brand, required this.confidence, @JsonKey(name: 'detailed_description') this.detailedDescription, @JsonKey(name: 'person_id') this.personId, @JsonKey(name: 'person_label') this.personLabel, @JsonKey(name: 'is_current_user_person') this.isCurrentUserPerson = false, @JsonKey(name: 'include_in_wardrobe') this.includeInWardrobe = true, this.status = 'detected'}): _colors = colors;
  

@override final  String tempId;
@override final  String category;
@override@JsonKey(name: 'sub_category') final  String? subCategory;
 final  List<String>? _colors;
@override List<String>? get colors {
  final value = _colors;
  if (value == null) return null;
  if (_colors is EqualUnmodifiableListView) return _colors;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

@override final  String? material;
@override final  String? pattern;
@override final  String? brand;
@override final  double confidence;
@override@JsonKey(name: 'detailed_description') final  String? detailedDescription;
@override@JsonKey(name: 'person_id') final  String? personId;
@override@JsonKey(name: 'person_label') final  String? personLabel;
@override@JsonKey(name: 'is_current_user_person') final  bool isCurrentUserPerson;
@override@JsonKey(name: 'include_in_wardrobe') final  bool includeInWardrobe;
@override@JsonKey() final  String status;

/// Create a copy of DetectedItemData
/// with the given fields replaced by the non-null parameter values.
@override @JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
_$DetectedItemDataCopyWith<_DetectedItemData> get copyWith => __$DetectedItemDataCopyWithImpl<_DetectedItemData>(this, _$identity);



@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is _DetectedItemData&&(identical(other.tempId, tempId) || other.tempId == tempId)&&(identical(other.category, category) || other.category == category)&&(identical(other.subCategory, subCategory) || other.subCategory == subCategory)&&const DeepCollectionEquality().equals(other._colors, _colors)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.confidence, confidence) || other.confidence == confidence)&&(identical(other.detailedDescription, detailedDescription) || other.detailedDescription == detailedDescription)&&(identical(other.personId, personId) || other.personId == personId)&&(identical(other.personLabel, personLabel) || other.personLabel == personLabel)&&(identical(other.isCurrentUserPerson, isCurrentUserPerson) || other.isCurrentUserPerson == isCurrentUserPerson)&&(identical(other.includeInWardrobe, includeInWardrobe) || other.includeInWardrobe == includeInWardrobe)&&(identical(other.status, status) || other.status == status));
}


@override
int get hashCode => Object.hash(runtimeType,tempId,category,subCategory,const DeepCollectionEquality().hash(_colors),material,pattern,brand,confidence,detailedDescription,personId,personLabel,isCurrentUserPerson,includeInWardrobe,status);

@override
String toString() {
  return 'DetectedItemData(tempId: $tempId, category: $category, subCategory: $subCategory, colors: $colors, material: $material, pattern: $pattern, brand: $brand, confidence: $confidence, detailedDescription: $detailedDescription, personId: $personId, personLabel: $personLabel, isCurrentUserPerson: $isCurrentUserPerson, includeInWardrobe: $includeInWardrobe, status: $status)';
}


}

/// @nodoc
abstract mixin class _$DetectedItemDataCopyWith<$Res> implements $DetectedItemDataCopyWith<$Res> {
  factory _$DetectedItemDataCopyWith(_DetectedItemData value, $Res Function(_DetectedItemData) _then) = __$DetectedItemDataCopyWithImpl;
@override @useResult
$Res call({
 String tempId, String category,@JsonKey(name: 'sub_category') String? subCategory, List<String>? colors, String? material, String? pattern, String? brand, double confidence,@JsonKey(name: 'detailed_description') String? detailedDescription,@JsonKey(name: 'person_id') String? personId,@JsonKey(name: 'person_label') String? personLabel,@JsonKey(name: 'is_current_user_person') bool isCurrentUserPerson,@JsonKey(name: 'include_in_wardrobe') bool includeInWardrobe, String status
});




}
/// @nodoc
class __$DetectedItemDataCopyWithImpl<$Res>
    implements _$DetectedItemDataCopyWith<$Res> {
  __$DetectedItemDataCopyWithImpl(this._self, this._then);

  final _DetectedItemData _self;
  final $Res Function(_DetectedItemData) _then;

/// Create a copy of DetectedItemData
/// with the given fields replaced by the non-null parameter values.
@override @pragma('vm:prefer-inline') $Res call({Object? tempId = null,Object? category = null,Object? subCategory = freezed,Object? colors = freezed,Object? material = freezed,Object? pattern = freezed,Object? brand = freezed,Object? confidence = null,Object? detailedDescription = freezed,Object? personId = freezed,Object? personLabel = freezed,Object? isCurrentUserPerson = null,Object? includeInWardrobe = null,Object? status = null,}) {
  return _then(_DetectedItemData(
tempId: null == tempId ? _self.tempId : tempId // ignore: cast_nullable_to_non_nullable
as String,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as String,subCategory: freezed == subCategory ? _self.subCategory : subCategory // ignore: cast_nullable_to_non_nullable
as String?,colors: freezed == colors ? _self._colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,confidence: null == confidence ? _self.confidence : confidence // ignore: cast_nullable_to_non_nullable
as double,detailedDescription: freezed == detailedDescription ? _self.detailedDescription : detailedDescription // ignore: cast_nullable_to_non_nullable
as String?,personId: freezed == personId ? _self.personId : personId // ignore: cast_nullable_to_non_nullable
as String?,personLabel: freezed == personLabel ? _self.personLabel : personLabel // ignore: cast_nullable_to_non_nullable
as String?,isCurrentUserPerson: null == isCurrentUserPerson ? _self.isCurrentUserPerson : isCurrentUserPerson // ignore: cast_nullable_to_non_nullable
as bool,includeInWardrobe: null == includeInWardrobe ? _self.includeInWardrobe : includeInWardrobe // ignore: cast_nullable_to_non_nullable
as bool,status: null == status ? _self.status : status // ignore: cast_nullable_to_non_nullable
as String,
  ));
}


}

/// @nodoc
mixin _$DetectedItemDataWithImage {

 String get tempId; String get category;@JsonKey(name: 'sub_category') String? get subCategory; List<String>? get colors; String? get material; String? get pattern; String? get brand; double get confidence;@JsonKey(name: 'detailed_description') String? get detailedDescription;@JsonKey(name: 'person_id') String? get personId;@JsonKey(name: 'person_label') String? get personLabel;@JsonKey(name: 'is_current_user_person') bool get isCurrentUserPerson;@JsonKey(name: 'include_in_wardrobe') bool get includeInWardrobe; String get status;/// Generated product image (data URL format: data:image/png;base64,...)
 String? get generatedImageUrl;/// Error message if generation failed
 String? get generationError;/// User-editable name
 String? get name;/// User-editable tags
 List<String>? get tags;
/// Create a copy of DetectedItemDataWithImage
/// with the given fields replaced by the non-null parameter values.
@JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
$DetectedItemDataWithImageCopyWith<DetectedItemDataWithImage> get copyWith => _$DetectedItemDataWithImageCopyWithImpl<DetectedItemDataWithImage>(this as DetectedItemDataWithImage, _$identity);



@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is DetectedItemDataWithImage&&(identical(other.tempId, tempId) || other.tempId == tempId)&&(identical(other.category, category) || other.category == category)&&(identical(other.subCategory, subCategory) || other.subCategory == subCategory)&&const DeepCollectionEquality().equals(other.colors, colors)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.confidence, confidence) || other.confidence == confidence)&&(identical(other.detailedDescription, detailedDescription) || other.detailedDescription == detailedDescription)&&(identical(other.personId, personId) || other.personId == personId)&&(identical(other.personLabel, personLabel) || other.personLabel == personLabel)&&(identical(other.isCurrentUserPerson, isCurrentUserPerson) || other.isCurrentUserPerson == isCurrentUserPerson)&&(identical(other.includeInWardrobe, includeInWardrobe) || other.includeInWardrobe == includeInWardrobe)&&(identical(other.status, status) || other.status == status)&&(identical(other.generatedImageUrl, generatedImageUrl) || other.generatedImageUrl == generatedImageUrl)&&(identical(other.generationError, generationError) || other.generationError == generationError)&&(identical(other.name, name) || other.name == name)&&const DeepCollectionEquality().equals(other.tags, tags));
}


@override
int get hashCode => Object.hash(runtimeType,tempId,category,subCategory,const DeepCollectionEquality().hash(colors),material,pattern,brand,confidence,detailedDescription,personId,personLabel,isCurrentUserPerson,includeInWardrobe,status,generatedImageUrl,generationError,name,const DeepCollectionEquality().hash(tags));

@override
String toString() {
  return 'DetectedItemDataWithImage(tempId: $tempId, category: $category, subCategory: $subCategory, colors: $colors, material: $material, pattern: $pattern, brand: $brand, confidence: $confidence, detailedDescription: $detailedDescription, personId: $personId, personLabel: $personLabel, isCurrentUserPerson: $isCurrentUserPerson, includeInWardrobe: $includeInWardrobe, status: $status, generatedImageUrl: $generatedImageUrl, generationError: $generationError, name: $name, tags: $tags)';
}


}

/// @nodoc
abstract mixin class $DetectedItemDataWithImageCopyWith<$Res>  {
  factory $DetectedItemDataWithImageCopyWith(DetectedItemDataWithImage value, $Res Function(DetectedItemDataWithImage) _then) = _$DetectedItemDataWithImageCopyWithImpl;
@useResult
$Res call({
 String tempId, String category,@JsonKey(name: 'sub_category') String? subCategory, List<String>? colors, String? material, String? pattern, String? brand, double confidence,@JsonKey(name: 'detailed_description') String? detailedDescription,@JsonKey(name: 'person_id') String? personId,@JsonKey(name: 'person_label') String? personLabel,@JsonKey(name: 'is_current_user_person') bool isCurrentUserPerson,@JsonKey(name: 'include_in_wardrobe') bool includeInWardrobe, String status, String? generatedImageUrl, String? generationError, String? name, List<String>? tags
});




}
/// @nodoc
class _$DetectedItemDataWithImageCopyWithImpl<$Res>
    implements $DetectedItemDataWithImageCopyWith<$Res> {
  _$DetectedItemDataWithImageCopyWithImpl(this._self, this._then);

  final DetectedItemDataWithImage _self;
  final $Res Function(DetectedItemDataWithImage) _then;

/// Create a copy of DetectedItemDataWithImage
/// with the given fields replaced by the non-null parameter values.
@pragma('vm:prefer-inline') @override $Res call({Object? tempId = null,Object? category = null,Object? subCategory = freezed,Object? colors = freezed,Object? material = freezed,Object? pattern = freezed,Object? brand = freezed,Object? confidence = null,Object? detailedDescription = freezed,Object? personId = freezed,Object? personLabel = freezed,Object? isCurrentUserPerson = null,Object? includeInWardrobe = null,Object? status = null,Object? generatedImageUrl = freezed,Object? generationError = freezed,Object? name = freezed,Object? tags = freezed,}) {
  return _then(_self.copyWith(
tempId: null == tempId ? _self.tempId : tempId // ignore: cast_nullable_to_non_nullable
as String,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as String,subCategory: freezed == subCategory ? _self.subCategory : subCategory // ignore: cast_nullable_to_non_nullable
as String?,colors: freezed == colors ? _self.colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,confidence: null == confidence ? _self.confidence : confidence // ignore: cast_nullable_to_non_nullable
as double,detailedDescription: freezed == detailedDescription ? _self.detailedDescription : detailedDescription // ignore: cast_nullable_to_non_nullable
as String?,personId: freezed == personId ? _self.personId : personId // ignore: cast_nullable_to_non_nullable
as String?,personLabel: freezed == personLabel ? _self.personLabel : personLabel // ignore: cast_nullable_to_non_nullable
as String?,isCurrentUserPerson: null == isCurrentUserPerson ? _self.isCurrentUserPerson : isCurrentUserPerson // ignore: cast_nullable_to_non_nullable
as bool,includeInWardrobe: null == includeInWardrobe ? _self.includeInWardrobe : includeInWardrobe // ignore: cast_nullable_to_non_nullable
as bool,status: null == status ? _self.status : status // ignore: cast_nullable_to_non_nullable
as String,generatedImageUrl: freezed == generatedImageUrl ? _self.generatedImageUrl : generatedImageUrl // ignore: cast_nullable_to_non_nullable
as String?,generationError: freezed == generationError ? _self.generationError : generationError // ignore: cast_nullable_to_non_nullable
as String?,name: freezed == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String?,tags: freezed == tags ? _self.tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,
  ));
}

}


/// Adds pattern-matching-related methods to [DetectedItemDataWithImage].
extension DetectedItemDataWithImagePatterns on DetectedItemDataWithImage {
/// A variant of `map` that fallback to returning `orElse`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeMap<TResult extends Object?>(TResult Function( _DetectedItemDataWithImage value)?  $default,{required TResult orElse(),}){
final _that = this;
switch (_that) {
case _DetectedItemDataWithImage() when $default != null:
return $default(_that);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// Callbacks receives the raw object, upcasted.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case final Subclass2 value:
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult map<TResult extends Object?>(TResult Function( _DetectedItemDataWithImage value)  $default,){
final _that = this;
switch (_that) {
case _DetectedItemDataWithImage():
return $default(_that);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `map` that fallback to returning `null`.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case final Subclass value:
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? mapOrNull<TResult extends Object?>(TResult? Function( _DetectedItemDataWithImage value)?  $default,){
final _that = this;
switch (_that) {
case _DetectedItemDataWithImage() when $default != null:
return $default(_that);case _:
  return null;

}
}
/// A variant of `when` that fallback to an `orElse` callback.
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return orElse();
/// }
/// ```

@optionalTypeArgs TResult maybeWhen<TResult extends Object?>(TResult Function( String tempId,  String category, @JsonKey(name: 'sub_category')  String? subCategory,  List<String>? colors,  String? material,  String? pattern,  String? brand,  double confidence, @JsonKey(name: 'detailed_description')  String? detailedDescription, @JsonKey(name: 'person_id')  String? personId, @JsonKey(name: 'person_label')  String? personLabel, @JsonKey(name: 'is_current_user_person')  bool isCurrentUserPerson, @JsonKey(name: 'include_in_wardrobe')  bool includeInWardrobe,  String status,  String? generatedImageUrl,  String? generationError,  String? name,  List<String>? tags)?  $default,{required TResult orElse(),}) {final _that = this;
switch (_that) {
case _DetectedItemDataWithImage() when $default != null:
return $default(_that.tempId,_that.category,_that.subCategory,_that.colors,_that.material,_that.pattern,_that.brand,_that.confidence,_that.detailedDescription,_that.personId,_that.personLabel,_that.isCurrentUserPerson,_that.includeInWardrobe,_that.status,_that.generatedImageUrl,_that.generationError,_that.name,_that.tags);case _:
  return orElse();

}
}
/// A `switch`-like method, using callbacks.
///
/// As opposed to `map`, this offers destructuring.
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case Subclass2(:final field2):
///     return ...;
/// }
/// ```

@optionalTypeArgs TResult when<TResult extends Object?>(TResult Function( String tempId,  String category, @JsonKey(name: 'sub_category')  String? subCategory,  List<String>? colors,  String? material,  String? pattern,  String? brand,  double confidence, @JsonKey(name: 'detailed_description')  String? detailedDescription, @JsonKey(name: 'person_id')  String? personId, @JsonKey(name: 'person_label')  String? personLabel, @JsonKey(name: 'is_current_user_person')  bool isCurrentUserPerson, @JsonKey(name: 'include_in_wardrobe')  bool includeInWardrobe,  String status,  String? generatedImageUrl,  String? generationError,  String? name,  List<String>? tags)  $default,) {final _that = this;
switch (_that) {
case _DetectedItemDataWithImage():
return $default(_that.tempId,_that.category,_that.subCategory,_that.colors,_that.material,_that.pattern,_that.brand,_that.confidence,_that.detailedDescription,_that.personId,_that.personLabel,_that.isCurrentUserPerson,_that.includeInWardrobe,_that.status,_that.generatedImageUrl,_that.generationError,_that.name,_that.tags);case _:
  throw StateError('Unexpected subclass');

}
}
/// A variant of `when` that fallback to returning `null`
///
/// It is equivalent to doing:
/// ```dart
/// switch (sealedClass) {
///   case Subclass(:final field):
///     return ...;
///   case _:
///     return null;
/// }
/// ```

@optionalTypeArgs TResult? whenOrNull<TResult extends Object?>(TResult? Function( String tempId,  String category, @JsonKey(name: 'sub_category')  String? subCategory,  List<String>? colors,  String? material,  String? pattern,  String? brand,  double confidence, @JsonKey(name: 'detailed_description')  String? detailedDescription, @JsonKey(name: 'person_id')  String? personId, @JsonKey(name: 'person_label')  String? personLabel, @JsonKey(name: 'is_current_user_person')  bool isCurrentUserPerson, @JsonKey(name: 'include_in_wardrobe')  bool includeInWardrobe,  String status,  String? generatedImageUrl,  String? generationError,  String? name,  List<String>? tags)?  $default,) {final _that = this;
switch (_that) {
case _DetectedItemDataWithImage() when $default != null:
return $default(_that.tempId,_that.category,_that.subCategory,_that.colors,_that.material,_that.pattern,_that.brand,_that.confidence,_that.detailedDescription,_that.personId,_that.personLabel,_that.isCurrentUserPerson,_that.includeInWardrobe,_that.status,_that.generatedImageUrl,_that.generationError,_that.name,_that.tags);case _:
  return null;

}
}

}

/// @nodoc


class _DetectedItemDataWithImage implements DetectedItemDataWithImage {
  const _DetectedItemDataWithImage({required this.tempId, required this.category, @JsonKey(name: 'sub_category') this.subCategory, final  List<String>? colors, this.material, this.pattern, this.brand, required this.confidence, @JsonKey(name: 'detailed_description') this.detailedDescription, @JsonKey(name: 'person_id') this.personId, @JsonKey(name: 'person_label') this.personLabel, @JsonKey(name: 'is_current_user_person') this.isCurrentUserPerson = false, @JsonKey(name: 'include_in_wardrobe') this.includeInWardrobe = true, this.status = 'detected', this.generatedImageUrl, this.generationError, this.name, final  List<String>? tags}): _colors = colors,_tags = tags;
  

@override final  String tempId;
@override final  String category;
@override@JsonKey(name: 'sub_category') final  String? subCategory;
 final  List<String>? _colors;
@override List<String>? get colors {
  final value = _colors;
  if (value == null) return null;
  if (_colors is EqualUnmodifiableListView) return _colors;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}

@override final  String? material;
@override final  String? pattern;
@override final  String? brand;
@override final  double confidence;
@override@JsonKey(name: 'detailed_description') final  String? detailedDescription;
@override@JsonKey(name: 'person_id') final  String? personId;
@override@JsonKey(name: 'person_label') final  String? personLabel;
@override@JsonKey(name: 'is_current_user_person') final  bool isCurrentUserPerson;
@override@JsonKey(name: 'include_in_wardrobe') final  bool includeInWardrobe;
@override@JsonKey() final  String status;
/// Generated product image (data URL format: data:image/png;base64,...)
@override final  String? generatedImageUrl;
/// Error message if generation failed
@override final  String? generationError;
/// User-editable name
@override final  String? name;
/// User-editable tags
 final  List<String>? _tags;
/// User-editable tags
@override List<String>? get tags {
  final value = _tags;
  if (value == null) return null;
  if (_tags is EqualUnmodifiableListView) return _tags;
  // ignore: implicit_dynamic_type
  return EqualUnmodifiableListView(value);
}


/// Create a copy of DetectedItemDataWithImage
/// with the given fields replaced by the non-null parameter values.
@override @JsonKey(includeFromJson: false, includeToJson: false)
@pragma('vm:prefer-inline')
_$DetectedItemDataWithImageCopyWith<_DetectedItemDataWithImage> get copyWith => __$DetectedItemDataWithImageCopyWithImpl<_DetectedItemDataWithImage>(this, _$identity);



@override
bool operator ==(Object other) {
  return identical(this, other) || (other.runtimeType == runtimeType&&other is _DetectedItemDataWithImage&&(identical(other.tempId, tempId) || other.tempId == tempId)&&(identical(other.category, category) || other.category == category)&&(identical(other.subCategory, subCategory) || other.subCategory == subCategory)&&const DeepCollectionEquality().equals(other._colors, _colors)&&(identical(other.material, material) || other.material == material)&&(identical(other.pattern, pattern) || other.pattern == pattern)&&(identical(other.brand, brand) || other.brand == brand)&&(identical(other.confidence, confidence) || other.confidence == confidence)&&(identical(other.detailedDescription, detailedDescription) || other.detailedDescription == detailedDescription)&&(identical(other.personId, personId) || other.personId == personId)&&(identical(other.personLabel, personLabel) || other.personLabel == personLabel)&&(identical(other.isCurrentUserPerson, isCurrentUserPerson) || other.isCurrentUserPerson == isCurrentUserPerson)&&(identical(other.includeInWardrobe, includeInWardrobe) || other.includeInWardrobe == includeInWardrobe)&&(identical(other.status, status) || other.status == status)&&(identical(other.generatedImageUrl, generatedImageUrl) || other.generatedImageUrl == generatedImageUrl)&&(identical(other.generationError, generationError) || other.generationError == generationError)&&(identical(other.name, name) || other.name == name)&&const DeepCollectionEquality().equals(other._tags, _tags));
}


@override
int get hashCode => Object.hash(runtimeType,tempId,category,subCategory,const DeepCollectionEquality().hash(_colors),material,pattern,brand,confidence,detailedDescription,personId,personLabel,isCurrentUserPerson,includeInWardrobe,status,generatedImageUrl,generationError,name,const DeepCollectionEquality().hash(_tags));

@override
String toString() {
  return 'DetectedItemDataWithImage(tempId: $tempId, category: $category, subCategory: $subCategory, colors: $colors, material: $material, pattern: $pattern, brand: $brand, confidence: $confidence, detailedDescription: $detailedDescription, personId: $personId, personLabel: $personLabel, isCurrentUserPerson: $isCurrentUserPerson, includeInWardrobe: $includeInWardrobe, status: $status, generatedImageUrl: $generatedImageUrl, generationError: $generationError, name: $name, tags: $tags)';
}


}

/// @nodoc
abstract mixin class _$DetectedItemDataWithImageCopyWith<$Res> implements $DetectedItemDataWithImageCopyWith<$Res> {
  factory _$DetectedItemDataWithImageCopyWith(_DetectedItemDataWithImage value, $Res Function(_DetectedItemDataWithImage) _then) = __$DetectedItemDataWithImageCopyWithImpl;
@override @useResult
$Res call({
 String tempId, String category,@JsonKey(name: 'sub_category') String? subCategory, List<String>? colors, String? material, String? pattern, String? brand, double confidence,@JsonKey(name: 'detailed_description') String? detailedDescription,@JsonKey(name: 'person_id') String? personId,@JsonKey(name: 'person_label') String? personLabel,@JsonKey(name: 'is_current_user_person') bool isCurrentUserPerson,@JsonKey(name: 'include_in_wardrobe') bool includeInWardrobe, String status, String? generatedImageUrl, String? generationError, String? name, List<String>? tags
});




}
/// @nodoc
class __$DetectedItemDataWithImageCopyWithImpl<$Res>
    implements _$DetectedItemDataWithImageCopyWith<$Res> {
  __$DetectedItemDataWithImageCopyWithImpl(this._self, this._then);

  final _DetectedItemDataWithImage _self;
  final $Res Function(_DetectedItemDataWithImage) _then;

/// Create a copy of DetectedItemDataWithImage
/// with the given fields replaced by the non-null parameter values.
@override @pragma('vm:prefer-inline') $Res call({Object? tempId = null,Object? category = null,Object? subCategory = freezed,Object? colors = freezed,Object? material = freezed,Object? pattern = freezed,Object? brand = freezed,Object? confidence = null,Object? detailedDescription = freezed,Object? personId = freezed,Object? personLabel = freezed,Object? isCurrentUserPerson = null,Object? includeInWardrobe = null,Object? status = null,Object? generatedImageUrl = freezed,Object? generationError = freezed,Object? name = freezed,Object? tags = freezed,}) {
  return _then(_DetectedItemDataWithImage(
tempId: null == tempId ? _self.tempId : tempId // ignore: cast_nullable_to_non_nullable
as String,category: null == category ? _self.category : category // ignore: cast_nullable_to_non_nullable
as String,subCategory: freezed == subCategory ? _self.subCategory : subCategory // ignore: cast_nullable_to_non_nullable
as String?,colors: freezed == colors ? _self._colors : colors // ignore: cast_nullable_to_non_nullable
as List<String>?,material: freezed == material ? _self.material : material // ignore: cast_nullable_to_non_nullable
as String?,pattern: freezed == pattern ? _self.pattern : pattern // ignore: cast_nullable_to_non_nullable
as String?,brand: freezed == brand ? _self.brand : brand // ignore: cast_nullable_to_non_nullable
as String?,confidence: null == confidence ? _self.confidence : confidence // ignore: cast_nullable_to_non_nullable
as double,detailedDescription: freezed == detailedDescription ? _self.detailedDescription : detailedDescription // ignore: cast_nullable_to_non_nullable
as String?,personId: freezed == personId ? _self.personId : personId // ignore: cast_nullable_to_non_nullable
as String?,personLabel: freezed == personLabel ? _self.personLabel : personLabel // ignore: cast_nullable_to_non_nullable
as String?,isCurrentUserPerson: null == isCurrentUserPerson ? _self.isCurrentUserPerson : isCurrentUserPerson // ignore: cast_nullable_to_non_nullable
as bool,includeInWardrobe: null == includeInWardrobe ? _self.includeInWardrobe : includeInWardrobe // ignore: cast_nullable_to_non_nullable
as bool,status: null == status ? _self.status : status // ignore: cast_nullable_to_non_nullable
as String,generatedImageUrl: freezed == generatedImageUrl ? _self.generatedImageUrl : generatedImageUrl // ignore: cast_nullable_to_non_nullable
as String?,generationError: freezed == generationError ? _self.generationError : generationError // ignore: cast_nullable_to_non_nullable
as String?,name: freezed == name ? _self.name : name // ignore: cast_nullable_to_non_nullable
as String?,tags: freezed == tags ? _self._tags : tags // ignore: cast_nullable_to_non_nullable
as List<String>?,
  ));
}


}

// dart format on
