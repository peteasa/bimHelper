
import argparse
import bonsai.tool as tool
import bpy
import ifcopenshell.api
import ifcopenshell.util.representation
import ifcopenshell.util.unit
import json
import math
from mathutils import Matrix, Vector
import numpy as np
import sys

class IfcHelper:
    @classmethod
    def bpy_obj_by_id(cls, ifc_obj_id):
        """Strictly speaking this is a Bonsai helper"""
        bpy_obj = None
        for o in bpy.data.objects:
            if hasattr(o, 'BIMObjectProperties'):
                if o.BIMObjectProperties.ifc_definition_id == ifc_obj_id:
                    bpy_obj = o
                    break

        # Could replace this with
        # ifc_obj = ifc_model.by_id(ifc_obj_id)
        # if not a valid id the following fails with RuntimeError: Instance #99 not found
        # also get_object uses ifc_obj.id() but we already know the id
        # blender_obj = tool.Ifc.get_object(ifc_obj)
        # print(blender_obj, ifc_obj)
        return bpy_obj

    @classmethod
    def bpy_obj_to_name(cls, prepend, elem, bpy_obj):
        """Strictly speaking this is a Bonsai helper"""
        parts = bpy_obj.name.split('{}{}/'.format(prepend, elem))
        # Note: could choose elem/name if the result is not unique
        # print('bpy_obj_to_name', bpy_obj.name, prepend, elem, parts[-1])

        return parts[-1]

    @classmethod
    def get_ends(cls, ifc_obj):
        """Strictly speaking this is a Bonsai helper"""
        length = 0.0
        shape = tool.Wall.get_length_and_height(ifc_obj)
        if not shape is None:
            length = round(float(shape[0]), 5)
        matrix_np = ifcopenshell.util.placement.get_placement(ifc_obj.ObjectPlacement, should_return_si=True)
        xyz_near = matrix_np[:, 3][:3]
        far_end_np = matrix_np @ Vector((length, 0, 0, 1))
        xyz_far = far_end_np[:3]

        return (xyz_near, xyz_far)

    @classmethod
    def get_parent(cls, child_obj):
        parent = None
        for rel in getattr(child_obj, 'Decomposes', []):
            # IfcRelAggregates
            parent = rel.RelatingObject
            break

        for rel in getattr(child_obj, 'ContainedInStructure', []):
            # IfcRelContainedInSpatialStructure
            parent = rel.RelatingStructure
            break

        return parent

    @classmethod
    def get_children(cls, parent_obj, child_obj_type = None):
        children = []
        for rel in getattr(parent_obj, 'IsDecomposedBy', []):
            # is a IfcRelAggregates
            if child_obj_type is None:
                for c in rel.RelatedObjects:
                    children.append(c)
            else:
                for c in rel.RelatedObjects:
                    if c.is_a(child_obj_type):
                        children.append(c)
        for rel in getattr(parent_obj, 'ContainsElements', []):
            # is a IfcRelContainedInSpatialStructure
            if child_obj_type is None:
                for c in rel.RelatedElements:
                    children.append(c)
            else:
                for c in rel.RelatedElements:
                    if c.is_a(child_obj_type):
                        children.append(c)

        return children

    @classmethod
    def visit_children(cls, children, visitor, child_obj_type = None):
        for child in children:
            if not child_obj_type is None and not child.is_a(child_obj_type):
                continue

            visitor(child)

    @classmethod
    def child_is_mine(cls, ifc_elem, parent_obj, child_obj):
        rtn = False
        for d in child_obj.Decomposes:
            parent = d.RelatingObject
            if parent.is_a(ifc_elem) and parent.id() == parent_obj.id():
                rtn = True
                break

        return rtn

    @classmethod
    def get_fillers(cls, parent_obj, ifc_class = '*'):
        rtn = []
        for r in parent_obj.HasOpenings or []:
            opening = r.RelatedOpeningElement
            for fill in opening.HasFillings or []:
                a_child_obj = fill.RelatedBuildingElement
                if ifc_class == '*' or a_child_obj.is_a(ifc_class):
                    rtn.append(a_child_obj)

        return rtn

    @classmethod
    def get_opening(cls, child_obj):
        opening = None
        for r in child_obj.FillsVoids or []:
            opening = r.RelatingOpeningElement
            break

        return opening

    @classmethod
    def get_relating_element(cls, child_obj):
        wall = None
        for r in child_obj.FillsVoids or []:
            opening = r.RelatingOpeningElement
            if 1 < len(opening.VoidsElements):
                print('WARNING multiple VoidsElements found for {}: {} id: {}'.format(
                    opening.is_a(), opening.Name, opening.id()))
            for rel in opening.VoidsElements or []:
                wall = rel.RelatingBuildingElement
                break

        return wall

    @classmethod
    def get_flip(cls, ifc_obj):
        wall = cls.get_relating_element(ifc_obj)
        result = 'UNKNOWN'
        if not wall is None:
            wall_np = ifcopenshell.util.placement.get_placement(wall.ObjectPlacement)
            ifc_obj_np = ifcopenshell.util.placement.get_placement(ifc_obj.ObjectPlacement)
            relative = np.linalg.inv(wall_np) @ ifc_obj_np
            ifc_obj_y = relative[:3, 1]
            dot = np.dot(ifc_obj_y, [0, 1, 0])
            if dot < -0.9:
                result = 'FLIPPED'
            elif dot > 0.9:
                result = 'NORMAL'
            else:
                result = 'OTHER ORIENTATION'

        return result

    @classmethod
    def obj_to_material_layer_set(cls, ifc_obj):
        material = ifcopenshell.util.element.get_material(ifc_obj)
        if material:
            if material.is_a('IfcMaterialLayerSetUsage'):
                layer_set = material.ForLayerSet
            elif material.is_a('IfcMaterialLayerSet'):
                layer_set = material
            else:
                layer_set = None

        return layer_set

    @classmethod
    def obj_to_thickness(cls, ifc_obj):
        total_thickness = 0.0
        layer_set = cls.obj_to_material_layer_set(ifc_obj)
        if 0:
            print('layer_set: {}: {} id: {}'.format(layer_set.is_a(), layer_set.LayerSetName, layer_set.id()))
        if layer_set:
            for layer in layer_set.MaterialLayers:
                total_thickness += layer.LayerThickness

        return round(total_thickness, 5)

    @classmethod
    def obj_to_type(cls, ifc_obj):
        ifc_obj_type = None
        for idx, t in enumerate(ifc_obj.IsTypedBy):
            if 0 == idx:
                ifc_obj_type = t.RelatingType
            else:
                print('WARNING {} id: {} has multiple types: {}'.format(
                    ifc_obj.is_a(), ifc_obj.id(), t.RelatingType.is_a()))

        return ifc_obj_type

    @classmethod
    def type_to_ifc_objs(cls, ifc_obj_type, ifc_obj_id = '*'):
        ifc_objs = []
        for idx, rel in enumerate(ifc_obj_type.Types):
            for ifc_obj in rel.RelatedObjects:
                if ifc_obj_id == '*' or ifc_obj_id == ifc_obj.id():
                    ifc_objs.append(ifc_obj)

        return ifc_objs

    @classmethod
    def set_position_from_ifc_obj(cls, visitor):
        matrix_np = ifcopenshell.util.placement.get_placement(visitor.ifc_obj.ObjectPlacement, should_return_si=True)
        xyz = matrix_np[:, 3][:3]
        visitor.location = xyz.tolist()
        euler = ifcopenshell.util.shape_builder.np_matrix_to_euler(matrix_np)
        visitor.rotation_euler_z = round(float(np.degrees(euler[2])), 5)

    @classmethod
    def set_relative_position_from_parent(cls, visitor):
        child_matrix = ifcopenshell.util.placement.get_placement(
            visitor.ifc_obj.ObjectPlacement, should_return_si=True)
        parent_matrix = ifcopenshell.util.placement.get_placement(
            visitor.parent.ifc_obj.ObjectPlacement, should_return_si=True)
        relative_matrix_np = np.linalg.inv(parent_matrix) @ child_matrix
        xyz = relative_matrix_np[:, 3][:3]
        visitor.location = xyz.tolist()
        euler = ifcopenshell.util.shape_builder.np_matrix_to_euler(relative_matrix_np)
        visitor.rotation_euler_z = round(np.degrees(euler[2]), 5)

    @classmethod
    def set_length_and_height_from_ifc_obj(cls, visitor):
        opening = cls.get_opening(visitor.ifc_obj)
        if opening is None:
            print('WARNING {}: {} id: {} has no opening!'.format(
                visitor.ifc_obj.is_a(), visitor.ifc_obj.Name, visitor.ifc_obj.id()))
            visitor.length = 0.0
            visitor.height = 0.0
        else:
            settings = ifcopenshell.geom.settings()
            shape = ifcopenshell.geom.create_shape(settings, opening)
            geometry = shape.geometry
            visitor.length = round(ifcopenshell.util.shape.get_x(geometry), 5)
            visitor.height = round(ifcopenshell.util.shape.get_z(geometry), 5)

    @classmethod
    def get_representations(cls, ifc_obj, context = None, subcontext = None, target_view = None):
        representations = []
        for rep in getattr(ifc_obj.Representation, 'Representations', []) or []:
            if context is None and subcontext is None and target_view is None:
                representations.append(rep)
                continue
            """See for example Plan context type https://standards.buildingsmart.org/IFC/RELEASE/IFC4/FINAL/HTML/link/ifcgeometricrepresentationcontext.htm
            """
            r_context = rep.ContextOfItems.ContextType
            if not context is None and context in r_context:
                representations.append(rep)
                continue
            """See for example Footprint subcontext type https://standards.buildingsmart.org/IFC/RELEASE/IFC4/FINAL/HTML/link/footprint-geometry.htm
            """
            r_subcontext = rep.ContextOfItems.ContextIdentifier
            if not subcontext is None and subcontext in r_subcontext:
                representations.append(rep)
                continue
            """For example PLAN_VIEW See: https://standards.buildingsmart.org/IFC/RELEASE/IFC4/FINAL/HTML/link/ifcgeometricrepresentationcontext.htm
            """
            r_target_view = rep.ContextOfItems.TargetView
            if not target_view is None and target_view in r_target_view:
                representations.append(rep)
                continue

        return representations

    @classmethod
    def representations_visitor(cls, parent, item, visitor, visited_maps = None, depth = 0):
        if visited_maps is None:
            visited_maps = set()
        if item.is_a('IfcMappedItem'):
            mapping_id = item.MappingSource.id()
            if mapping_id in visited_maps or 10 < depth:
                print('WARNING possibly recursion parent: {} id: {} mapping: {} depth: {}'.format(
                    parent.is_a(), parent.id(), mapping_id, idx))
            else:
                visited_maps.add(mapping_id)
                visitor(parent, item)

                mapped_representation = ( item.MappingSource.MappedRepresentation )
                for mapped_item in mapped_representation.Items:
                    cls.representations_visitor(item, mapped_item, visitor,
                                                visited_maps = visited_maps, depth = depth + 1)

                visited_maps.remove(mapping_id)
        else:
            visitor(parent, item)

    @classmethod
    def visit_ifc_obj_representations(cls, ifc_obj, visitor):
        for representation in getattr(ifc_obj.Representation, 'Representations', []) or []:
            visitor(ifc_obj, representation, start_root = True)
            for item in representation.Items:
                cls.representations_visitor(representation, item, visitor)

class Meta:
    def __init__(self):
        self._dont_save = set()
        if not hasattr(self, 'basefn'):
            self.basefn = type(self).__name__.lower()

        # find all the setters in the hierarchy
        self._setters = { name
                          for cls in type(self).__mro__
                          for name, prop in cls.__dict__.items()
                          if isinstance(prop, property) and prop.fset is not None }
        if not hasattr(self, '_dont_load'):
            self._dont_load = set()
        self._populate_dont_save()

    def _populate_dont_save(self):
        self._dont_save = set(self.__dict__)

    @property
    def get(self):
        if 0:
            rtn = {}
            for k, v in self.__dict__.items():
                if not self._dont_save_member(k):
                    try:
                        val = self._serialise(v)
                        json.dumps( {k: val} )
                        rtn[self._member_to_name(k)] = val
                    except:
                        print('WARNING serialise of {} not supported: {}'.format(k, type(v)))
                        self._dont_save.add(k)
        else:
            rtn = { self._member_to_name(k): self._serialise(v)
                    for k, v in self.__dict__.items()
                    if not self._dont_save_member(k) }

        return rtn

    def _member_to_name(self, k):
        rtn = k
        if '_' == k[0] and k[1:] in self._setters:
            rtn = k[1:]

        return rtn

    def _name_to_member(self, k):
        rtn = k
        if k in self._setters:
            rtn = '_' + k

        return rtn

    def _dont_save_member(self, k):
        rtn = False
        if k in self._dont_save:
            rtn = True
        elif '_' == k[0] and k[1:] in self._setters:
            rtn = False

        return rtn

    @classmethod
    def _serialise(cls, value):
        rtn = value
        # TODO requires matching load()
        # TODO perhaps convert numpy arrays to lists and back again!
        # if isinstance(value, Meta):
        if isinstance(value, dict):
            rtn = {k: cls._serialise(v) for k, v in value.items()}
        elif isinstance(value, (list, tuple)):
            rtn = [cls._serialise(v) for v in value]

        return rtn

    @classmethod
    def save_json(cls, basefn, io):
        if 0 < len(basefn):
            with open('{}.json'.format(basefn), 'w') as fh:
                #json.dump(io, fh, indent=4)
                json.dump(io, fh)
        else:
            print('ERROR failed to save {}.json'.format(basefn))

    def save(self, basefn = None):
        if basefn is None:
            basefn = self.basefn
        self.save_json(basefn, self.get)

    @classmethod
    def load_json(cls, basefn):
        io = {}
        jsonfn = '{}.json'.format(basefn)
        try:
            with open(jsonfn) as fh:
                io = json.load(fh)
        except:
            print('ERROR failed to load {}'.format(jsonfn))
            io = {}

        return io

    def load(self, basefn = None, io = None):
        if io is None:
            if basefn == None:
                basefn = self.basefn
            io = self.load_json(basefn)
        for k, v in io.items():
            if k in self._dont_load:
                continue
            if k in self._setters:
                setattr(self, '_{}'.format(k), v)
            else:
                setattr(self, '{}'.format(k), v)

class CMeta(Meta):
    def __init__(self, elemtype, elem, **kwargs):
        self.elemtype = elemtype.strip()
        if not 'prepend' in kwargs and 'parent' in kwargs and not kwargs['parent'] is None:
            kwargs['prepend'] = kwargs['parent'].prepend
        self.prepend = kwargs['prepend'] if 'prepend' in kwargs else ''
        self.elem = elem.strip()
        self.parent = kwargs['parent'] if 'parent' in kwargs else None
        if self.parent is None:
            self.parent = self
        if not 'name' in kwargs:
            name = None
        else:
            name = kwargs['name']

        self.name = name
        self.child_objs = {}
        self.child_bobjs = {}
        self.hb_obj = None
        self.ifc_obj = kwargs['ifc_obj'] if 'ifc_obj' in kwargs else None
        self.bpy_obj = kwargs['bpy_obj'] if 'bpy_obj' in kwargs else None
        super().__init__()

        self.children = []
        for k, v in kwargs.items():
            setattr(self, k, v)

    @property
    def reference(self):
        p = self.parent
        if p == self:
            p = None
        else:
            p = self.parent.name

        return {'name': self.name, 'elemtype': self.elemtype, 'elem': self.elem, 'parent': p}

    @property
    def get(self):
        rtn = {'data': super().get}
        for c in self.child_objs:
            if not c in rtn['data']['children']:
                rtn['data']['children'].append(c)
        for c in self.child_bobjs:
            if not c in rtn['data']['children']:
                rtn['data']['children'].append(c)

        return rtn

    def createWithUniqueName(self, plugin_obj):
        if 'Ifc' in self.prepend:
            print('createWithUniqueName', plugin_obj)
        else:
            if self.name is None:
                plugin_obj.create(self.elem)
            else:
                plugin_obj.create(self.name)

            self.name = plugin_obj.obj.name

    def create(self, plugin_obj, bpy_obj = None):
        if 'Ifc' in self.prepend:
            self.ifc_obj = plugin_obj
        else:
            self.hb_obj = plugin_obj

        if bpy_obj is None:
            self.getBpobj(self.name)
        elif not bpy_obj == self.bpy_obj:
            if not self.bpy_obj is None:
                print('WARNING: overwriting bpy_obj: {} with {}'.format(self.bpy_obj.name, bpy_obj.name))
            self.bpy_obj = bpy_obj

        p = self.parent
        print('creating: {}'.format(self.name))
        if not p == self:
            p.child_objs[self.name] = self

    def read(self):
        p = self.parent
        if not p == self:
            p.child_objs[self.name] = self
            if not self.bpy_obj is None:
                p.child_bobjs[self.name] = self.bpy_obj

        print('reading', self.name)

    def childern_to_save(self):
        self.children = []
        for k, v in self.child_objs.items():
            if hasattr(v, 'dontsave') and v.dontsave:
                continue

            self.children.append(k)

    def save(self, basefn = None, parentio = None):
        io = {}
        if not parentio is None:
            io = parentio

        io[self.name] = self.get
        ref = self.reference
        for k, v in ref.items():
            io[self.name][k] = v
        self.childern_to_save()
        for c in self.children:
            if c in self.child_objs:
                self.child_objs[c].save(parentio = io)

        if parentio is None:
            if basefn is None:
                basefn = self.basefn
            self.save_json(basefn, io)

class Container(CMeta):
    """Examples are blender scenes and IfcProject
    only contains lists of names of other items
    """
    def __init__(self, elem, **kwargs):
        super().__init__('Container', elem, **kwargs)

    def getBpobj(self, name):
        # print(name, self.ifc_obj, self.ifc_obj.id())
        if self.bpy_obj is None and 'Ifc' in self.prepend:
            self.bpy_obj = IfcHelper.bpy_obj_by_id(self.ifc_obj.id())
            self.name = IfcHelper.bpy_obj_to_name(self.prepend, self.elem, self.bpy_obj)
            ifc_model = tool.Ifc.get()
            if 0:
                print('getBpobj {} is ifc: {}'.format(
                    self.name,
                    ifc_model.by_id(self.bpy_obj.BIMObjectProperties.ifc_definition_id).Name))

        return self.bpy_obj

class IfcProject(Container):
    """Only one IfcProject is active in a session
    """
    @classmethod
    def find_IfcProject(cls, bpy_obj, idx = 0):
        proj = None
        if bpy_obj.parent.elem == 'Project':
            proj = bpy_obj.parent
        elif idx < 10 and not bpy_obj == bpy_obj.parent:
            proj = IfcProject.find_IfcProject(bpy_obj.parent, idx = idx + 1)

        return proj

    def __init__(self, **kwargs):
        kwargs['prepend'] = 'Ifc'
        super().__init__('Project', **kwargs)

    def create(self):
        ifc_model = tool.Ifc.get()
        projects = [p for p in ifc_model.by_type('IfcProject')]
        ifc_obj = None
        if 0 < len(projects):
            ifc_obj = projects[0]
            self.name = ifc_obj.Name
        if 1 < len(projects):
            print('WARNING only the first used of: {}'.format([p.Name for p in projects]))

        super().create(ifc_obj)
        self.read()

    def read(self):
        super().read()
        ifc_model = tool.Ifc.get()
        prepend = self.prepend

        bpy_obj = bpy.data.collections.get('IfcTypeProduct')
        if not bpy_obj is None:
            obj = TypeProducts(parent = self,
                              name = 'TypeProducts',
                              ifc_obj = None,
                              bpy_obj = bpy_obj)
            obj.create()

        elem = 'Site'
        for s in ifc_model.by_type('{}{}'.format(prepend, elem)):
            bpy_obj = IfcHelper.bpy_obj_by_id(s.id())
            if not bpy_obj is None:
                obj = Site(parent = self,
                           name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                           ifc_obj = s,
                           bpy_obj = bpy_obj)
                obj.create()
            else:
                print('TODO addSite id: {} name: {}'.format(s.id(), s.Name))

    def saveifc(basefn):
        print('INFO saving: {}.ifc'.format(basefn))
        bpy.ops.bim.save_project(filepath=basefn)

class HBProject(Container):
    """Only one HBProject is active in a session
    """
    def __init__(self, **kwargs):
        super().__init__('Project', **kwargs)

    def savehb(self, basefn):
        # Note no need to save args.blenderfn if ifc project has been saved!
        # bpy.ops.wm.save_mainfile(filepath='{}.blend'.format(basefn))
        pass

class TypeProducts(Container):
    """
    """
    def __init__(self, **kwargs):
        super().__init__('TypeProducts', **kwargs)

    def create(self):
        super().create(self.ifc_obj)
        self.read()

    def read(self):
        super().read()
        ifc_model = tool.Ifc.get()
        prepend = self.prepend
        for child in ifc_model.by_type('IfcTypeProduct'):
            bpy_obj = IfcHelper.bpy_obj_by_id(child.id())
            if child.is_a() == 'IfcWallType' and not bpy_obj is None:
                elem = 'WallType'
                obj = WallType(parent = self,
                           name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                           ifc_obj = child,
                           bpy_obj = bpy_obj)
                obj.create()
            elif child.is_a() == 'IfcDoorType' and not bpy_obj is None:
                elem = 'DoorType'
                obj = DoorType(parent = self,
                           name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                           ifc_obj = child,
                           bpy_obj = bpy_obj)
                obj.create()
            elif child.is_a() == 'IfcWindowType' and not bpy_obj is None:
                elem = 'WindowType'
                obj = WindowType(parent = self,
                           name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                           ifc_obj = child,
                           bpy_obj = bpy_obj)
                obj.create()
            else:
                print('TODO Type id: {} type: {} name: {}'.format(child.id(), child.is_a(), child.Name))

class WallType(Container):
    """
    """
    def __init__(self, **kwargs):
        super().__init__('WallType', **kwargs)

    def create(self):
        super().create(self.ifc_obj)
        self.read()

    def read(self):
        super().read()
        self.thickness = IfcHelper.obj_to_thickness(self.ifc_obj)

class DoorType(Container):
    """
    """
    def __init__(self, **kwargs):
        super().__init__('DoorType', **kwargs)

    def create(self):
        super().create(self.ifc_obj)
        self.read()

    def read(self):
        super().read()

class WindowType(Container):
    """
    """
    def __init__(self, **kwargs):
        super().__init__('WindowType', **kwargs)

    def create(self):
        super().create(self.ifc_obj)
        self.read()

    def read(self):
        super().read()

class Site(Container):
    """Multiple Site's can be active in a session
    """
    def __init__(self, **kwargs):
        super().__init__('Site', **kwargs)

    def create(self):
        super().create(self.ifc_obj)
        self.read()

    def read(self):
        super().read()
        if 'Ifc' in self.prepend:
            ifc_model = tool.Ifc.get()
            prepend = self.prepend
            elem = 'Building'
            for child in ifc_model.by_type('IfcBuilding'):
                b_obj = tool.Ifc.get_object(child)
                if IfcHelper.child_is_mine('{}{}'.format(self.prepend, self.elem),
                                         self.ifc_obj,
                                         child):
                    bpy_obj = IfcHelper.bpy_obj_by_id(child.id())
                    if not bpy_obj is None:
                        obj = Building(parent = self,
                                       name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                                       ifc_obj = child,
                                       bpy_obj = bpy_obj)
                        obj.create()
                    else:
                        print('TODO addBuilding id: {} name: {}'.format(s.id(), s.Name))

class Building(Container):
    """
    """
    def __init__(self, **kwargs):
        super().__init__('Building', **kwargs)

    def create(self):
        super().create(self.ifc_obj)
        self.read()

    def read(self):
        super().read()
        if 'Ifc' in self.prepend:
            ifc_model = tool.Ifc.get()
            prepend = 'IfcBuilding'
            elem = 'Storey'
            for child in ifc_model.by_type('IfcBuildingStorey'):
                b_obj = tool.Ifc.get_object(child)
                if IfcHelper.child_is_mine('{}{}'.format(self.prepend, self.elem),
                                         self.ifc_obj,
                                         child):
                    bpy_obj = IfcHelper.bpy_obj_by_id(child.id())
                    if not bpy_obj is None:
                        obj = Storey(parent = self,
                                     name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                                     ifc_obj = child,
                                     bpy_obj = bpy_obj)
                        obj.create()
                    else:
                        print('TODO addStorey id: {} name: {}'.format(s.id(), s.Name))

class Storey(Container):
    """
    """
    def __init__(self, **kwargs):
        self.ifc_objs = {}
        kwargs['prepend'] = 'IfcBuilding'
        super().__init__('Storey', **kwargs)

    def visit_ifc_children(self, visitor, ifc_obj_type = None):
        children = IfcHelper.get_children(self.ifc_obj)
        for child in children:
            if child.is_a(ifc_obj_type):
                visitor(child)

    def create(self):
        super().create(self.ifc_obj)
        self.read()

    def read(self):
        super().read()
        ifc_model = tool.Ifc.get()
        prepend = 'Ifc'
        elem = 'Wall'
        for child in ifc_model.by_type('IfcWall'):
            for rel in child.ContainedInStructure:
                if rel.is_a('IfcRelContainedInSpatialStructure') and self.ifc_obj.id() == rel.RelatingStructure.id():
                    bpy_obj = IfcHelper.bpy_obj_by_id(child.id())
                    if not bpy_obj is None:
                        elem = 'Wall'
                        wobj = Wall(parent = self,
                                   name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                                   ifc_obj = child,
                                   bpy_obj = bpy_obj)
                        wobj.create()
                        for name in wobj.child_bobjs:
                            bpy_obj = wobj.child_bobjs[name]
                            ifc_obj = tool.Ifc.get_entity(bpy_obj)
                            if 'IfcDoor' == ifc_obj.is_a():
                                elem = 'Door'
                                wobj.addDoor(
                                    name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                                    ifc_obj = ifc_obj,
                                    bpy_obj = bpy_obj)
                            if 'IfcWindow' == ifc_obj.is_a():
                                elem = 'Window'
                                wobj.addWindow(
                                    name = IfcHelper.bpy_obj_to_name(prepend, elem, bpy_obj),
                                    ifc_obj = ifc_obj,
                                    bpy_obj = bpy_obj)

        pathexplorer = PathExplorer(self)
        self.visit_ifc_children(pathexplorer.wall_visitor, ifc_obj_type = 'IfcWall')
        for k, v in pathexplorer.paths.items():
            for wall, end in v.items():
                if wall in self.child_objs:
                    self.child_objs[wall].paths[k] = v

class Room(Container):
    """Multiple Room's can be active in a session
    these can simply be blender scenes
    """
    def __init__(self, elem, **kwargs):
        super().__init__('', 'Room', **kwargs)

class Geo(CMeta):
    """Geo Objects can contain other Geo Objects
    """
    def __init__(self, elem, **kwargs):
        super().__init__('Geo', elem, **kwargs)

    def getBpobj(self, name):
        self.bpy_obj = None
        for oidx, o in enumerate(bpy.data.objects):
            if hasattr(o, 'name') and o.name == self.name:
                self.bpy_obj = o
                break

        return self.bpy_obj

    def read(self):
        super().read()

        self.scenes = [s.name for s in self.bpy_obj.users_scene]
        for cidx, c in enumerate(self.bpy_obj.children):
            cname = c.name.lower()
            if 'obj_' in cname:
                pass
            else:
                self.child_bobjs[c.name] = c

class PathExplorer:
    @classmethod
    def populate_paths(cls, paths, name, ends):
        if not ends[0] in paths:
            paths[ends[0]] = {}
        if not name in paths[ends[0]]:
            paths[ends[0]][name] = 'near'
        if not ends[1] in paths:
            paths[ends[1]] = {}
        if not name in paths[ends[1]]:
            paths[ends[1]][name] = 'far'

    def __init__(self, container):
        self.container = container
        self.paths = {}

    def add_ifc_obj(self, ifc_obj):
        name = IfcHelper.bpy_obj_to_name('Ifc', 'Wall', IfcHelper.bpy_obj_by_id(ifc_obj.id()))
        self.populate_paths(self.paths, name, self.container.child_objs[name].ends)

        return name

    def _conn_visitor(self, conn_type, cu, other):
        # https://standards.buildingsmart.org/IFC/RELEASE/IFC4/FINAL/HTML/ (no picture)
        # https://standards.buildingsmart.org/IFC/RELEASE/IFC4_3/HTML/lexical/IfcConnectionTypeEnum.htm
        # https://standards.buildingsmart.org/IFC/RELEASE/IFC4/FINAL/HTML/ (no picture)
        # https://standards.buildingsmart.org/IFC/RELEASE/IFC4_1/FINAL/HTML/link/ifcrelconnectspathelements.htm
        # ConnectionType can be one of ATSTART, ATPATH, ATEND (or NOTDEFINED)
        # the origin and end of the wall are separate to the path ie
        # the origin local coordinates: (0,0,0) may have the ConnectionType ATSTART or ATEND
        #
        # src/bonsai/bonsai/bim/module/model/profile.py
        # The Bonsai Description can contain BUTT or MITRE or None (not part of Ifc4)
        #
        if 'ATPATH' in conn_type:
            if 0:
                print(cu.ends, other.ends,
                      Wall.point_on_local_x(cu.start, cu.end, cu.line, Vector(other.ends_np[0])),
                      Wall.point_on_local_x(cu.start, cu.end, cu.line, Vector(other.ends_np[1])))
            if Wall.point_on_local_x(cu.start, cu.end, cu.line, Vector(other.ends_np[0])):
                self.paths[other.ends[0]][cu.name] = 'onlocalx'
            elif Wall.point_on_local_x(cu.start, cu.end, cu.line, Vector(other.ends_np[1])):
                self.paths[other.ends[1]][cu.name] = 'onlocalx'

    def wall_visitor(self, ifc_obj):
        name = self.add_ifc_obj(ifc_obj)
        if 0:
            print('Path connections for {}: {} id: {} ends: {}'.format(
                ifc_obj.is_a(), name, ifc_obj.id(), self.container.child_objs[name].ends))
        if 0:
            print('Topology ConnectedFrom: previous to {} id: {}: '.format(ifc_obj.is_a(), ifc_obj.id()))
        for c in ifc_obj.ConnectedFrom:
            if not c.is_a('IfcRelConnectsPathElements'):
                continue
            cu = c.RelatedElement
            if cu.id() == ifc_obj.id():
                bk = c.RelatingElement
                name_bk = self.add_ifc_obj(bk)
                self._conn_visitor(c.RelatedConnectionType,
                                   self.container.child_objs[name],
                                   self.container.child_objs[name_bk])
                if 0:
                    print(c.is_a(), c.id(),
                          bk.is_a(), bk.id(), c.RelatingConnectionType, c.Description,
                          c.RelatedConnectionType, cu.is_a(), cu.id(),
                          c.RelatingPriorities, c.RelatedPriorities, c.ConnectionGeometry)
            else:
                print('WARNING invalid {}: {} id: {} is: {}'.format(
                    ifc_obj.is_a(), name, ifc_obj.id(),
                    c.RelatedElement.id()))

        if 0:
            print('Topology {} id: {} ConnectedTo: next'.format(ifc_obj.is_a(), ifc_obj.id()))
        for c in ifc_obj.ConnectedTo:
            if not c.is_a('IfcRelConnectsPathElements'):
                continue
            cu = c.RelatingElement
            if cu.id() == ifc_obj.id():
                fw = c.RelatedElement
                name_fw = self.add_ifc_obj(fw)
                self._conn_visitor(c.RelatingConnectionType,
                                   self.container.child_objs[name],
                                   self.container.child_objs[name_fw])
                if 0:
                    print(c.is_a(), c.id(),
                          cu.is_a(), cu.id(), c.RelatingConnectionType, c.Description,
                          c.RelatedConnectionType, fw.is_a(), fw.id(),
                          c.RelatingPriorities, c.RelatedPriorities, c.ConnectionGeometry)
            else:
                print('WARNING invalid {}: {} id: {} is: {}'.format(
                    ifc_obj.is_a(), name, ifc_obj.id(),
                    c.RelatingElement.id()))

class Wall(Geo):
    @classmethod
    def point_on_local_x(cls, start, end, line, point, tolerance = 0.001):
        if line.length == 0:
            return (point - start).length <= tolerance

        to_point = point - start
        t = to_point.dot(line) / line.length_squared
        closest = start + t * line
        distance = (point - closest).length

        return distance <= tolerance and -tolerance <= t * line.length <= line.length + tolerance

    @classmethod
    def ends_to_names(cls, ends_np):
        rtn = [0, 0]
        for e in range(2):
            for c in range(3):
                rtn[e] += int(pow(1000, c) * (100 + int(10 * round(float(ends_np[e][c]), 3))))

        return rtn

    def __init__(self, **kwargs):
        self.ends_np = None
        self.start = None
        self.end = None
        self.line = None
        if 'parent' in kwargs and 'Ifc' in kwargs['parent'].prepend:
            kwargs['prepend'] = 'IfcWall/'

        self.ends = None
        super().__init__('Wall', **kwargs)
        self.paths = {}

    def create(self):
        # reference
        if not 'Ifc' in self.prepend: self.bpy_obj = self.getBpobj(self.name)
        if self.bpy_obj is None:
            #wall = hb_types.GeoNodeWall()
            super().createWithUniqueName(wall)
            print('TODO Wall create')
            if 0:
                wall.obj.location = self.location
                wall.obj.rotation_euler.z = math.radians(self.rotation_euler_z)
                wall.set_input('Length', self.length)
                wall.set_input('Height', self.height)
                wall.set_input('Thickness', self.thickness)
            super().create(wall)
        else:
            self.ends_np = IfcHelper.get_ends(self.ifc_obj)
            self.ends = self.ends_to_names(self.ends_np)
            self.start = Vector(self.ends_np[0])
            self.end = Vector(self.ends_np[1])
            self.line = self.end - self.start

            IfcHelper.set_position_from_ifc_obj(self)
            shape = tool.Wall.get_length_and_height(self.ifc_obj)
            if not shape is None:
                self.length = round(float(shape[0]), 5)
                self.height = round(float(shape[1]), 5)

            types = IfcProject.find_IfcProject(self).child_objs['TypeProducts'].child_objs
            obj_type = IfcHelper.obj_to_type(self.ifc_obj)
            thickness = 0.0
            type_name = ''
            if 0 < len(types) and not obj_type is None:
                name = obj_type.Name
                key = next(iter(types))
                if name in types:
                    key = name
                    type_name = name

                if hasattr(types[key], 'thickness'):
                    thickness = round(types[key].thickness, 5)

            if 0.0 == thickness:
                print('WARNING {} no thickness Wall type: {}'.format(self.name, type_name))

            self.type_name = type_name
            self.thickness = thickness

            # Bonsai does not save fillers in the blender IfcWall object
            # so we find these separately
            for ifc_obj in IfcHelper.get_fillers(self.ifc_obj):
                bpy_obj = IfcHelper.bpy_obj_by_id(ifc_obj.id())
                name = IfcHelper.bpy_obj_to_name('', ifc_obj.is_a(), bpy_obj)
                self.child_bobjs[name] = bpy_obj
                print('{} found: {}'.format(self.name, bpy_obj.name))

            super().create(self.ifc_obj, self.bpy_obj)
            super().read()
            plugin_obj = self.ifc_obj

        return plugin_obj

    def positionDoor(self, **kwargs):
        pass

    def addDoor(self, **kwargs):
        door = Door(parent = self, **kwargs)
        door.create()

    def positionWindow(self, **kwargs):
        pass

    def addWindow(self, **kwargs):
        window = Window(parent = self, **kwargs)
        window.create()

class Door(Geo):
    def __init__(self, **kwargs):
        if 'parent' in kwargs and 'Ifc' in kwargs['parent'].prepend:
            kwargs['prepend'] = 'IfcDoor/'
        super().__init__('Door', **kwargs)

    def create(self):
        # reference
        if not 'Ifc' in self.prepend: self.bpy_obj = self.getBpobj(self.name)
        if self.bpy_obj is None:
            #door = hb_types.GeoNodeWall()
            super().createWithUniqueName(door)
            print('TODO Door create')
            if 0:
                door.obj['IS_ENTRY_DOOR_BP'] = True
                door.obj['MENU_ID'] = 'HOME_BUILDER_MT_door_commands'
                door.set_input('Dim X', props.door_single_width)
                door.set_input('Dim Y', self.parent.hb_obj.get_input('Thickness'))
                door.set_input('Dim Z', props.door_height)
                door.obj.color = add_on_prefs.door_window_color
                if props.show_entry_door_and_window_cages:
                    door.obj.display_type = 'TEXTURED'
                    door.obj.show_in_front = True
                else:
                    door.obj.display_type = 'WIRE'

                door.obj.parent = self.parent.hb_obj.obj
                door.obj.location.x = self.location_x

            super().create(door)
        else:
            IfcHelper.set_relative_position_from_parent(self)
            self.location_x = round(float(self.location[0]), 5)
            IfcHelper.set_length_and_height_from_ifc_obj(self)

            super().create(self.ifc_obj, self.bpy_obj)
            super().read()
            plugin_obj = self.ifc_obj

        return plugin_obj

class Window(Geo):
    def __init__(self, **kwargs):
        if 'parent' in kwargs and 'Ifc' in kwargs['parent'].prepend:
            kwargs['prepend'] = 'IfcWindow/'
        super().__init__('Window', **kwargs)

    def create(self):
        # reference
        if not 'Ifc' in self.prepend: self.bpy_obj = self.getBpobj(self.name)
        if self.bpy_obj is None:
            #widow = hb_types.GeoNodeWall()
            super().createWithUniqueName(window)
            print('TODO Window create')
            if 0:
                window.obj['IS_WINDOW_BP'] = True
                window.obj['MENU_ID'] = 'HOME_BUILDER_MT_window_commands'
                window.set_input('Dim X', props.window_width)
                window.set_input('Dim Y', self.parent.hb_obj.get_input('Thickness'))
                window.set_input('Dim Z', props.window_height)
                window.obj.color = add_on_prefs.door_window_color
                if props.show_entry_door_and_window_cages:
                    window.obj.display_type = 'TEXTURED'
                    window.obj.show_in_front = True
                else:
                    window.obj.display_type = 'WIRE'

                window.obj.parent = self.parent.hb_obj.obj
                window.obj.location.x = self.location_x
                window.obj.location.z = self.location_z

            super().create(window)
        else:
            IfcHelper.set_relative_position_from_parent(self)
            self.location_x = round(float(self.location[0]), 5)
            self.location_z = round(float(self.location[2]), 5)
            IfcHelper.set_length_and_height_from_ifc_obj(self)

            super().create(self.ifc_obj, self.bpy_obj)
            super().read()
            plugin_obj = self.ifc_obj

        return plugin_obj

def remove_ending(fn, ending, action_clear = False):
    bits = fn.split('.')
    end = bits[-1]
    filen = '.'.join(bits[:-1])
    if not ending == end:
        if action_clear: filen = ''
        else: filen = '.'.join(bits[:])

    return filen

def get_args():
    # usage example: blender --background --python create.py -- --ifcfn test
    # skip the arguments up to --
    argv = sys.argv
    argv = argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []

    parser = argparse.ArgumentParser(description='create / modify ifc project')
    parser.add_argument('-b', '--basefn', dest='basefn', type = str, help='new base name <base>.json <base>.ifc <base>.blend', default='')
    parser.add_argument('-d', '--datascene', dest='datascene', type = str, help='scene name for ifc data', default='')
    parser.add_argument('-f', '--freshsession', dest='freshsession', action='store_true', help='on load start a fresh session', default=False)
    parser.add_argument('-i', '--ifcfn', dest='ifcfn', type = str, help='base of filename <base>.ifc to load', default='')
    parser.add_argument('-j', '--jsonfn', dest='jsonfn', type = str, help='base of filename <base>.json to load', default='')

    args = parser.parse_args(argv)
    if '.blend' == sys.argv[1][-6:]:
        args.blenderfn = sys.argv[1]
    else:
        args.blenderfn = ''

    # today = '{}'.format(''.join(datetime.date.today().isoformat().split('-')))

    args.basefn = remove_ending(args.basefn, 'blend')
    args.basefn = remove_ending(args.basefn, 'ifc')
    args.basefn = remove_ending(args.basefn, 'json')
    args.ifcfn = remove_ending(args.ifcfn, 'ifc')
    args.jsonfn = remove_ending(args.jsonfn, 'json')
    args.blenderfn = remove_ending(args.blenderfn, 'blend', True)

    return args

def load_project(args):
    ifc_scene = None
    if len(args.datascene):
        for scene in bpy.data.scenes:
            if args.datascene == scene.name:
                ifc_scene = scene
                break

    if len(args.datascene) and ifc_scene is None:
        print('creating scene: {}'.format(args.datascene))
        ifc_scene = bpy.data.scenes.new(args.datascene)

    if not ifc_scene is None:
        bpy.context.window.scene = ifc_scene
        args.freshsession = False

    ifc_file = None
    if len(args.ifcfn) and hasattr(bpy.ops.bim, 'load_project'):
        print('loading: {}.ifc into {}'.format(args.ifcfn, bpy.context.scene.name))
        if len(args.blenderfn) and args.freshsession:
            print('WARNING cleaning: {}.blend'.format(args.blenderfn))
        elif args.freshsession:
            print('cleaning blender project')
        bpy.ops.bim.load_project(
            filepath='{}.ifc'.format(args.ifcfn),
            should_start_fresh_session=args.freshsession
        )

        if 0:
            # Note schema information etc is also available from the
            # runtime ifc_model
            from bonsai.bim.ifc import IFC_CONNECTED_TYPE, IfcStore
            print('INFORMATION Ifc project schema is: {} / {}'.format(
                IfcStore.file.schema_identifier,
                IfcStore.file.schema_version))

            ifc_file = IfcStore.get_file()

    elif hasattr(bpy.ops.bim, 'create_project'):
        print('creating new IPC project')
        bpy.ops.bim.new_project(preset='metric_m')
        tool.Loader.load_settings()
    else:
        print('WARNING no IPC project operations')

    if len(args.datascene) and hasattr(bpy.ops.bim, 'load_project'):
        print('setting should_save_metadata_for_this_file on scene: {}'.format(
            bpy.context.scene.name))
        props = tool.Project.get_project_props()
        props.should_save_metadata_for_this_file = True

def bfind_ifc_obj(ifc_model, ifc_type, ifc_parent = None, ifc_obj_id = None):
    ifc_obj = None
    for cifc_obj in ifc_model.by_type(ifc_type):
        if ifc_parent is None:
            ifc_obj = cifc_obj
            break
        if not IfcHelper.child_is_mine(ifc_parent.is_a(), ifc_parent, cifc_obj):
            continue
        if ifc_obj_id is None:
            ifc_obj = cifc_obj
            break
        if cifc_obj.id() == ifc_obj_id:
            ifc_obj = cifc_obj
            break

    return ifc_obj

def find_project(ifc_model):
    project = bfind_ifc_obj(ifc_model, 'IfcProject')
    if 0: print('adding to: {}: {} id: {}'.format(project.is_a(), project.Name, project.id()))

    return project

def find_site(ifc_model, project):
    site = bfind_ifc_obj(ifc_model, 'IfcSite', project)
    if 0: print('adding to: {}: {} id: {}'.format(site.is_a(), site.Name, site.id()))

    return site

def find_building(ifc_model, site):
    building = bfind_ifc_obj(ifc_model, 'IfcBuilding', site)
    if 0: print('adding to: {}: {} id: {}'.format(building.is_a(), building.Name, building.id()))

    return building

def find_storey(ifc_model, building):
    storey = bfind_ifc_obj(ifc_model, 'IfcBuildingStorey', building)
    if 0: print('adding to: {}: {} id: {}'.format(storey.is_a(), storey.Name, storey.id()))

    return storey

def create_wall_type(ifc_model):
    wall_type = ifcopenshell.api.root.create_entity(
        ifc_model,
        ifc_class = 'IfcWallType',
        name = 'Brick Cavity Wall',
        predefined_type = 'STANDARD'
    )

    return wall_type

def create_material_set(ifc_model):
    layer_set = ifcopenshell.api.material.add_material_set(
        ifc_model,
        name = 'Brick Cavity Wall',
        set_type = 'IfcMaterialLayerSet'
    )

    return layer_set

def create_material(ifc_model, project, wall_type, layer_set, dimension):
    # keep it simple for now just have one layer to represent the
    # cavity wall
    material = ifcopenshell.api.material.add_material(
        ifc_model,
        name = 'brick cavity wall',
        category = 'brick'
    )

    layer = ifcopenshell.api.material.add_layer(
        ifc_model,
        layer_set = layer_set,
        material = material
    )

    layer.LayerThickness = dimension # thickness / ifc_unit_scale

    # at this point the material is explicitly assigned
    ifcopenshell.api.material.assign_material(
        ifc_model,
        products = [wall_type],
        type = 'IfcMaterialLayerSet',
        material = layer_set
    )

    ifcopenshell.api.project.assign_declaration(
        ifc_model,
        definitions = [wall_type],
        relating_context = project
    )

    return layer

def add_ifc_type_obj_to_blender(ifc_type_obj, mesh = None):
    obj = bpy.data.objects.new('{}/{}'.format(ifc_type_obj.is_a(), ifc_type_obj.Name), mesh)

    # Link the IFC entity to the Blender object
    tool.Ifc.link(ifc_type_obj, obj)

    # Link it to the IFC type collection
    collection = bpy.data.collections.get('IfcTypeProduct')
    if collection is None:
        collection = bpy.data.collections.new('IfcTypeProduct')
        bpy.context.scene.collection.children.link(collection)

    if obj.name not in collection.objects:
        collection.objects.link(obj)

    return obj

def add_wall_view(ifc_model, wall, context, subcontext, target_view, common_settings):
    model_context = ifcopenshell.util.representation.get_context(
        ifc_model,
        context,
        subcontext,
        target_view
    )

    if subcontext == 'Axis':
        model_rep = ifcopenshell.api.geometry.add_axis_representation(
            ifc_model,
            context=model_context,
            axis=[ (0.0, 0.0),
                   (common_settings['length'], 0.0) ]
        )
    else: # subcontext == 'Body':
        model_rep = ifcopenshell.api.geometry.add_wall_representation(
            ifc_model,
            context = model_context,
            **common_settings
        )

    ifcopenshell.api.geometry.assign_representation(
        ifc_model,
        product = wall,
        representation = model_rep
    )

def add_wall_representations(ifc_model, wall, dimensions):
    common_settings = {
        'length': dimensions[0],
        'height': dimensions[2],
        'thickness': dimensions[1],
    }

    add_wall_view(ifc_model, wall, 'Plan', 'Axis', 'GRAPH_VIEW', common_settings)
    add_wall_view(ifc_model, wall, 'Model', 'Body', 'MODEL_VIEW', common_settings)

def position_wall(ifc_model, ifc_obj, location, rotation_euler_z):
    # use a numpy array rather than the Blender Matrix() equivalent
    # because at this point we are only working with ipcopenshell
    # this part would work without the Blender environment
    placement_np = np.eye(4)
    angle = math.radians(rotation_euler_z)

    placement_np[0, 0] = math.cos(angle)
    placement_np[0, 1] = -math.sin(angle)
    placement_np[1, 0] = math.sin(angle)
    placement_np[1, 1] = math.cos(angle)

    # Position
    placement_np[0, 3] = location.x
    placement_np[1, 3] = location.y
    placement_np[2, 3] = location.z

    ifcopenshell.api.geometry.edit_object_placement(
        ifc_model,
        product = ifc_obj,
        matrix = placement_np,
        is_si=True
    )

def create_blender_mesh(storey, ifc_obj):
    collection = bpy.data.collections.get('IfcBuildingStorey/{}'.format(storey.Name))
    settings = ifcopenshell.geom.settings()
    shape = ifcopenshell.geom.create_shape(settings, ifc_obj)
    # Bonsai alternative: shape = tool.Loader.create_generic_shape(ifc_obj)
    mesh = tool.Loader.create_mesh_from_shape(shape.geometry)
    mesh.name = tool.Loader.get_mesh_name_from_shape(shape.geometry)
    tool.Loader.link_mesh(shape, mesh)

    return shape, mesh

def add_ifc_obj_to_blender(storey, ifc_obj, mesh, placement_np):
    bpy_obj = bpy.data.objects.new(tool.Loader.get_name(ifc_obj), mesh)

    collection = bpy.data.collections.get('IfcBuildingStorey/{}'.format(storey.Name))
    collection.objects.link(bpy_obj)
    tool.Ifc.link(ifc_obj, bpy_obj)

    bpy_obj.matrix_world = tool.Loader.apply_blender_offset_to_matrix_world(
        bpy_obj,
        placement_np
    )

    tool.Geometry.record_object_position(bpy_obj)

    return bpy_obj

def create_wall():
    print('create_wall')
    length = 5.0
    thickness = 0.320
    height = 3.0
    dimensions = (length, thickness, height)

    x = 3.0
    y = 1.0
    z = 0.0
    rotation_euler_z = 135.0
    location = Vector((x, y, z))

    ifc_model = tool.Ifc.get()
    ifc_unit_scale = ifcopenshell.util.unit.calculate_unit_scale(ifc_model)

    project = find_project(ifc_model)
    site = find_site(ifc_model, project)
    building = find_building(ifc_model, site)
    storey = find_storey(ifc_model, building)

    # create the IfcWallType
    wall_type = create_wall_type(ifc_model)

    # create the IfcMaterial, IfcMaterialLayerSet
    layer_set = create_material_set(ifc_model)

    layer = create_material(ifc_model, project, wall_type, layer_set, dimensions[1] / ifc_unit_scale)

    # create blender object
    add_ifc_type_obj_to_blender(wall_type)

    # create the IfcWall
    ifc_obj = create_ifc_obj(ifc_model, storey, wall_type, 'IfcWall', 'Wall')

    # create_wall_shape(ifc_model, storey, ifc_obj, dimensions)
    add_wall_representations(ifc_model, ifc_obj, dimensions)
    position_wall(ifc_model, ifc_obj, location, rotation_euler_z)

    print('Created Ifc wall:', ifc_obj.GlobalId, ifc_obj.id())

    # create blender object
    shape, mesh = create_blender_mesh(storey, ifc_obj)
    placement_np = ifcopenshell.util.shape.get_shape_matrix(shape)
    bpy_obj = add_ifc_obj_to_blender(storey, ifc_obj, mesh, placement_np)

    print('Created Blender object:', bpy_obj.name)

    return ifc_model, storey, ifc_obj, bpy_obj

def create_door_type(ifc_model):
    door_type = ifcopenshell.api.root.create_entity(
        ifc_model,
        ifc_class = 'IfcDoorType',
        name = 'Door Type #1',
        predefined_type = 'DOOR'
    )

    ifcopenshell.api.attribute.edit_attributes(
        ifc_model,
        product = door_type,
        attributes = {
            'OperationType': 'SINGLE_SWING_LEFT',
            'ParameterTakesPrecedence': True
        }
    )

    return door_type

def add_door_view(ifc_model, door_type, context, subcontext, target_view, common_settings):
    model_context = ifcopenshell.util.representation.get_context(
        ifc_model,
        context,
        subcontext,
        target_view
    )

    model_rep = ifcopenshell.api.geometry.add_door_representation(
        ifc_model,
        context = model_context,
        **common_settings
    )

    ifcopenshell.api.geometry.assign_representation(
        ifc_model,
        product = door_type,
        representation = model_rep
    )

def create_common_door_settings(dimensions):
    lining_properties = {
        'LiningDepth': dimensions[1],
        'LiningThickness': 0.05,
        'LiningOffset': 0.0,
        'LiningToPanelOffsetX': 0.025,
        'LiningToPanelOffsetY': 0.025,
        'TransomThickness': 0.0,
        'TransomOffset': 0.0,
        'CasingThickness': 0.075,
        'CasingDepth': 0.005,
        'ThresholdDepth': dimensions[1],
        'ThresholdThickness': 0.025,
        'ThresholdOffset': 0.0,
    }

    panel_properties = {
        'PanelDepth': 0.035,
        'PanelWidth': 1.0,
        'FrameDepth': 0.035,
        'FrameThickness': 0.035,
    }

    common_settings = {
        'overall_width': dimensions[0],
        'overall_height': dimensions[2],
        'operation_type': 'SINGLE_SWING_LEFT',
        'lining_properties': lining_properties,
        'panel_properties': panel_properties
    }

    return common_settings

def add_door_representations(ifc_model, door_type, dimensions):
    common_settings = create_common_door_settings(dimensions)

    add_door_view(ifc_model, door_type, 'Model', 'Body', 'MODEL_VIEW', common_settings)
    add_door_view(ifc_model, door_type, 'Plan', 'Body', 'PLAN_VIEW', common_settings)
    add_door_view(ifc_model, door_type, 'Model', 'Profile', 'ELEVATION_VIEW', common_settings)

    return common_settings

def add_bbim_pset(ifc_model, ifc_obj, ifc_name, common_settings):
    # references
    # IfcOpenShell/src/bonsai/bonsai/bim/module/model/prop.py
    # IfcOpenShell/src/ifcopenshell-python/ifcopenshell/api/geometry/add_door_representation.py
    # IfcOpenShell/src/ifcopenshell-python/ifcopenshell/api/geometry/add_window_representation.py
    lining_properties = common_settings['lining_properties']
    bbim_lining_properties = {
        'lining_depth': lining_properties['LiningDepth'],
        'lining_thickness': lining_properties['LiningThickness'],
        'lining_offset': lining_properties['LiningOffset'],
        'lining_to_panel_offset_x': lining_properties['LiningToPanelOffsetX'],
        'lining_to_panel_offset_y': lining_properties['LiningToPanelOffsetY'],
        }
    if ifc_obj.is_a('IfcWallType'):
        bbim_lining_properties['transom_thickness'] = lining_properties['TransomThickness']
        bbim_lining_properties['transfom_offset'] = lining_properties['TransomOffset']
        bbim_lining_properties['casing_thickness'] = lining_properties['CasingThickness']
        bbim_lining_properties['casing_depth'] = lining_properties['CasingDepth']
        bbim_lining_properties['threshold_thickness'] = lining_properties['ThresholdThickness']
        bbim_lining_properties['threshold_depth'] = lining_properties['ThresholdDepth']
        bbim_lining_properties['threshold_offset'] = lining_properties['ThresholdOffset']

    panel_properties = common_settings['panel_properties']
    if ifc_obj.is_a('IfcDoor'):
        bbim_panel_properties = {
            'panel_depth': panel_properties['PanelDepth'],
            'panel_width_ratio': panel_properties['PanelWidth'],
        }
    if ifc_obj.is_a('IfcWindow'):
        bbim_panel_properties = {
            'frame_depth': [panel_properties[0]['FrameDepth'],
                            panel_properties[0]['FrameDepth'],
                            panel_properties[0]['FrameDepth']],
            'frame_thickness': [panel_properties[0]['FrameThickness'],
                                panel_properties[0]['FrameThickness'],
                                panel_properties[0]['FrameThickness']],
        }

    bbim_common_settings = {
        'overall_height': common_settings['overall_height'],
        'overall_width': common_settings['overall_width'],
        'lining_properties': bbim_lining_properties,
        'panel_properties': bbim_panel_properties,
    }
    if ifc_obj.is_a('IfcDoor'):
        bbim_common_settings['door_type'] = common_settings['operation_type']
    if ifc_obj.is_a('IfcWindow'):
        bbim_common_settings['window_type'] = common_settings['partition_type']

    pset = ifcopenshell.api.pset.add_pset(
        ifc_model,
        product = ifc_obj,
        name = ifc_name
    )

    # Store the parametric door data as an IFC IfcText property.
    ifcopenshell.api.pset.edit_pset(
        ifc_model,
        pset = pset,
        properties = {
            'Data': ifc_model.createIfcText(
                json.dumps(bbim_common_settings, default=list)
            )
        }
    )

def create_opening(ifc_model, wall, obj_name, obj_width, obj_height):
    product_representation = wall.Representation
    representations = product_representation.Representations
    body = None
    for rep in representations:
        if rep.RepresentationIdentifier == 'Body':
            body = rep.ContextOfItems
            break

    # see tool.Model.get_element_matrix() in particular
    # local to current parent object or global position
    # alternative is to use shape
    # placement_np = ifcopenshell.util.shape.get_shape_matrix(shape)
    # placement_np = ifcopenshell.util.placement.get_placement(wall.ObjectPlacement)
    # position = Matrix(placement_np)
    settings = ifcopenshell.geom.settings()
    shape = ifcopenshell.geom.create_shape(settings, wall)
    geometry = shape.geometry
    dimensions = (round(ifcopenshell.util.shape.get_x(geometry), 5),
                  round(ifcopenshell.util.shape.get_y(geometry), 5),
                  round(ifcopenshell.util.shape.get_z(geometry), 5))
    # rotation_euler_z = math.degrees(position.to_euler().z)

    # now overwrite the dimensions with the dimensions of the opening / door / window
    # using the thickness of the wall to generate the thickness of the opening / door / window
    dimensions = (obj_width, (dimensions[1]), obj_height)
    width = dimensions[0]
    height = dimensions[2]
    # NOTE if you change 0.2 then modify position_opening to match!
    thickness = dimensions[1] + 0.2

    opening = ifcopenshell.api.root.create_entity(
        ifc_model,
        ifc_class = 'IfcOpeningElement',
        name = obj_name
    )

    opening_rep = ifcopenshell.api.geometry.add_wall_representation(
        ifc_model,
        context = body,
        length = width,
        height = height,
        thickness = thickness
    )

    opening_rep = ifcopenshell.api.geometry.map_representation(
        ifc_model,
        representation=opening_rep
    )

    ifcopenshell.api.geometry.assign_representation(
        ifc_model,
        product = opening,
        representation = opening_rep
    )

    return dimensions, opening

def position_opening(ifc_model, wall, opening, obj_location_x, obj_location_y = 0.0, obj_location_z = 0.0, flip = False):
    wall_placement_np = ifcopenshell.util.placement.get_placement(wall.ObjectPlacement)
    wall_position = Matrix(wall_placement_np)

    opening_offset = Matrix.Translation(
        (obj_location_x, obj_location_y, obj_location_z)
    )

    if flip:
        settings = ifcopenshell.geom.settings()
        shape = ifcopenshell.geom.create_shape(settings, opening)
        geometry = shape.geometry
        dimensions = (round(ifcopenshell.util.shape.get_x(geometry), 5),
                      round(ifcopenshell.util.shape.get_y(geometry), 5),
                      round(ifcopenshell.util.shape.get_z(geometry), 5))

        # Rotate around the centre of the opening
        # NOTE if you change 0.2 then modify create_opening to match!
        shift = Matrix.Translation( (dimensions[0], (dimensions[1] - 0.2), 0.0) )
        rotate = Matrix.Rotation(math.pi, 4, 'Z')
        opening_matrix = wall_position @ opening_offset @ shift @ rotate
    else:
        opening_matrix = wall_position @ opening_offset

    ifcopenshell.api.geometry.edit_object_placement(
        ifc_model,
        product = opening,
        matrix = opening_matrix,
        is_si = True
    )

def cut_the_wall(ifc_model, wall, opening):
    ifcopenshell.api.feature.add_feature(
        ifc_model,
        feature = opening,
        element = wall
    )

def create_ifc_obj(ifc_model, storey, ifc_obj_type, ifc_obj_class, ifc_obj_name):
    ifc_obj = ifcopenshell.api.root.create_entity(
        ifc_model,
        ifc_class = ifc_obj_class,
        name = ifc_obj_name
    )

    ifcopenshell.api.type.assign_type(
        ifc_model,
        related_objects = [ifc_obj],
        relating_type = ifc_obj_type,
        should_map_representations=True
    )

    ifcopenshell.api.spatial.assign_container(
        ifc_model,
        products = [ifc_obj],
        relating_structure = storey
    )

    return ifc_obj

def complete_ifc_obj(ifc_model, ifc_obj, opening):
    opening_placement_np = ifcopenshell.util.placement.get_placement(
        opening.ObjectPlacement
    )

    ifcopenshell.api.geometry.edit_object_placement(
        ifc_model,
        product = ifc_obj,
        matrix = opening_placement_np,
        is_si=True
    )

    ifcopenshell.api.feature.add_filling(
        ifc_model,
        opening = opening,
        element = ifc_obj
    )

    return opening_placement_np

def assign_mesh_to_ifc_obj_old(ifc_model, ifc_obj_type, ifc_obj, mesh = None):
    if mesh is None:
        settings = ifcopenshell.geom.settings()
        shape = ifcopenshell.geom.create_shape(settings, ifc_obj)
        # Bonsai alternative: shape = tool.Loader.create_generic_shape(ifc_obj)
        geometry = shape.geometry
        mesh = tool.Loader.create_mesh_from_shape(geometry)
        mesh.name = tool.Loader.get_mesh_name_from_shape(geometry)
        tool.Loader.link_mesh(shape, mesh)

    add_ifc_type_obj_to_blender(ifc_obj_type, mesh = mesh)

    # ifc_obj_type_bpy_obj = tool.Ifc.get_object(ifc_obj_type)
    ifc_obj_bpy_obj = tool.Ifc.get_object(ifc_obj)
    ifc_obj_bpy_obj.data = mesh

def create_door(ifc_model, storey, wall, door_type = None):
    print('create_door')
    create_type = False
    if door_type is None:
        create_type = True
    if 0 and not create_type:
        for door in ifc_model.by_type('IfcDoor'):
            inspect_bonsai_ifc_obj_properties(door)
            for t in door.IsTypedBy:
                door_type = t.RelatingType
                break

    door_width = 0.9
    door_height = 2.1
    dimensions, opening = create_opening(
        ifc_model, wall, 'Door Opening',
        door_width, door_height)
    if create_type:
        door_x = 1.8
        flip = False
    else:
        door_x = 3.4
        flip = True
        common_settings = create_common_door_settings(dimensions)

    position_opening(ifc_model, wall, opening, door_x, flip = flip)
    cut_the_wall(ifc_model, wall, opening)

    if create_type:
        door_type = create_door_type(ifc_model)
        common_settings = add_door_representations(ifc_model, door_type, dimensions)

    door = create_ifc_obj(ifc_model, storey, door_type, 'IfcDoor', 'Door')
    add_bbim_pset(ifc_model, door, 'BBIM_Door', common_settings)
    opening_placement_np = complete_ifc_obj(ifc_model, door, opening)

    print('Created Ifc door: {} id: {} wall id: {}'.format(door.GlobalId, door.id(), wall.id()))
    if create_type:
        shape, mesh = create_blender_mesh(storey, door)
    else:
        door_type_obj = tool.Ifc.get_object(door_type)
        mesh = door_type_obj.data

    bpy_obj = add_ifc_obj_to_blender(storey, door, mesh, opening_placement_np)
    if create_type:
        add_ifc_type_obj_to_blender(door_type, mesh = mesh)

    wall_obj = tool.Ifc.get_object(wall)
    bpy.ops.bim.update_representation(
        obj=wall_obj.name
    )

    print('Created Blender object:', bpy_obj.name)

    return door_type

def create_window_type(ifc_model):
    window_type = ifcopenshell.api.root.create_entity(
        ifc_model,
        ifc_class = 'IfcWindowType',
        name = 'Window Type #1',
        predefined_type = 'WINDOW'
    )

    ifcopenshell.api.attribute.edit_attributes(
        ifc_model,
        product = window_type,
        attributes = {
            'PartitioningType': 'SINGLE_PANEL'
        }
    )

    return window_type

def add_window_view(ifc_model, window_type, context, subcontext, target_view, common_settings):
    model_context = ifcopenshell.util.representation.get_context(
        ifc_model,
        context,
        subcontext,
        target_view
    )

    model_rep = ifcopenshell.api.geometry.add_window_representation(
        ifc_model,
        context = model_context,
        **common_settings
    )

    ifcopenshell.api.geometry.assign_representation(
        ifc_model,
        product = window_type,
        representation = model_rep
    )

def create_common_window_settings(dimensions):
    lining_depth = 0.05
    lining_to_panel_offset_y = 0.025
    frame_depth = 0.035
    lining_offset = dimensions[1] - 0.05
    lining_properties = {
        'LiningDepth': lining_depth,
        'LiningThickness': 0.05,
        'LiningOffset': lining_offset,
        'LiningToPanelOffsetX': 0.025,
        'LiningToPanelOffsetY': lining_to_panel_offset_y,
    }
    panel_properties = {
        'FrameDepth': frame_depth,
        'FrameThickness': 0.035,
    }

    common_settings = {
        'overall_width': dimensions[0],
        'overall_height': dimensions[2],
        'partition_type': 'SINGLE_PANEL',
        'lining_properties': lining_properties,
        'panel_properties': [panel_properties]
    }

    return common_settings

def add_window_representations(ifc_model, window_type, dimensions):
    common_settings = create_common_window_settings(dimensions)

    add_window_view(ifc_model, window_type, 'Model', 'Profile', 'ELEVATION_VIEW', common_settings)
    add_window_view(ifc_model, window_type, 'Model', 'Body', 'MODEL_VIEW', common_settings)
    add_window_view(ifc_model, window_type, 'Plan', 'Body', 'PLAN_VIEW', common_settings)

    return common_settings

def create_window(ifc_model, storey, wall, window_type = None):
    print('create_window')
    create_type = False
    if window_type is None:
        create_type = True
    if 0 and not create_type:
        for window in ifc_model.by_type('IfcWindow'):
            inspect_bonsai_ifc_obj_properties(window)
            for t in window.IsTypedBy:
                window_type = t.RelatingType
                break

    window_width = 1.0
    window_height = 2.0
    dimensions, opening = create_opening(
        ifc_model, wall, 'Window Opening',
        window_width, window_height)
    if create_type:
        window_x = 0.4
        window_z = 0.5
        flip = True
    else:
        window_x = 3.4
        window_z = 0.5
        flip = False
        common_settings = create_common_window_settings(dimensions)

    position_opening(ifc_model, wall, opening, window_x, obj_location_z = window_z, flip = flip)
    cut_the_wall(ifc_model, wall, opening)

    if create_type:
        window_type = create_window_type(ifc_model)
        common_settings = add_window_representations(ifc_model, window_type, dimensions)

    window = create_ifc_obj(ifc_model, storey, window_type, 'IfcWindow', 'Window')
    add_bbim_pset(ifc_model, window, 'BBIM_Window', common_settings)
    opening_placement_np = complete_ifc_obj(ifc_model, window, opening)

    print('Created Ifc window: {} id: {} wall id: {}'.format(window.GlobalId, window.id(), wall.id()))
    if create_type:
        shape, mesh = create_blender_mesh(storey, window)
    else:
        window_type_obj = tool.Ifc.get_object(window_type)
        mesh = window_type_obj.data

    bpy_obj = add_ifc_obj_to_blender(storey, window, mesh, opening_placement_np)
    if create_type:
        add_ifc_type_obj_to_blender(window_type, mesh = mesh)

    wall_obj = tool.Ifc.get_object(wall)
    bpy.ops.bim.update_representation(
        obj=wall_obj.name
    )

    print('Created Blender object:', bpy_obj.name)

    return window_type

if __name__ == '__main__':
    args = get_args()
    load_project(args)

    if 1:
        ifc_model = tool.Ifc.get()
        print('INFORMATION Ifc project schema is: {} / {}'.format(
            ifc_model.schema_identifier,
            ifc_model.schema_version))

    if 1:
        ifc_model, storey, ifc_obj, bpy_obj = create_wall()
        door_type = create_door(ifc_model, storey, ifc_obj)
        if 0:
            # create a door using an existing door type
            create_door(ifc_model, storey, ifc_obj, door_type = door_type)
        window_type = create_window(ifc_model, storey, ifc_obj)
        if 1:
            # create a window using an existing window type
            create_window(ifc_model, storey, ifc_obj, window_type = window_type)

    ifcproject = IfcProject()
    ifcproject.create()

    # TEMP for now only save the json file
    if 1 and 0 < len(args.basefn):
        ifcproject.save(basefn = args.basefn)

    if 0 and 0 < len(args.basefn):
        ifcproject.saveifc(args.basefn)
