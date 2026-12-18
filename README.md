This is a test environment for integration with Bonsai, IfcOpenShell, Home_Builder_5 and Blender

## The idea
The idea behind these scripts is to be able to transfer data from an Ifc created model to a Home Builder design and visa versa.  The motivation comes from having completed a design in Blender only to find that new versions of Blender make it impossible to read my old design.

Time moves on and now there are now excellent tools (Ifc and Home Builder) that can be used to create a 3D model and to view and modify it in Blender.

The scripts allows me to export the basics of a design in an independent format (json).  Then using that independent file format recreated either an Ifc model or a Home Builder model.

IfcHelper code is under development to make it easier to read and construct models.  Perhaps some of these helper routines can be used to help you with your project?  If you have any suggestions about improvements let me know!

## WORK IN PROGRESS
These scripts are experimental so you are likely to loose data unless you are lucky: so make a backup of any designs before attempting to use these scripts.

## Compatibility between Ifc and Home Builder

One significant difference between the two systems is that Home Builder names items in line with Blender object naming requirements.  Ifc on the other hand is not dependent on Blender and does not save its data to the .blend file.  Each Ifc object has a unique global ID and a second id that I use most frequently.  Thus Bonsai can create walls in a different order and get Blender to generate a different Blender name for the same object in different sessions.

To begin to explore ways to tackle this significant difference I have create a new naming system for each wall using the end points of the walls to create a unique name.

## Supported features
Load an existing Ifc design (-i) and add an example wall, saving the basics to a json file (BIM_test.json).  Note only a very basic Ifc design is supported right now.
```
cd ifc
blender --python create.py -- -i BIM_test -b BIM_test -d BIM
```
Create a new Ifc design with the example wall, saving the basics to a json file (-b).
```
cd ifc
blender --python create.py -- -b BIM_test -d BIM
```
The Blender scene used for the Ifc design data can be changed (-d).  By default Ifc uses the default scene {Scene ;  Scene Collection}.  Control over the selected scene allows Ifc data to be saved in a different place to Home Builder data.  The scripts also allow the automation of saving both Ifc data and Blender data.  Without the appropriate configuration when the Ifc project is saved any local Blender specific modifications are lost.

## Blender
[Blender](https://github.com/blender) is a 3D modelling tool.

## IfcOpenShell
[IfcOpenShell](https://github.com/ifcopenshell/ifcopenshell) can be used standalone but by using [Bonsai](https://github.com/IfcOpenShell/IfcOpenShell/tree/v0.9.0/src/bonsai) can be used with Blender to create standards based building drawings.

## Home Builder 5
[Home Builder](https://creativedesigner3d.github.io/home_builder_3_docs/) ([home_builder_5](https://github.com/CreativeDesigner3D/home_builder_5)) is a 3D modelling tool that can help with interior design.

## Feedback is welcome!
If you are interested in helping out with the development of these helper scripts create a Pull request and I will consider adding your contributions.