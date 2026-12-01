## GPA
**Summary:** This module performs Generalized Procrustes Analysis (GPA) with or without scaling shape configurations to unit size, conducts principal component analysis (PCA) of GPA aligned shape coordinates, provides graphical output of GPA results and real-time 3D visualization of PC warps either using the landmarks of mean shape, or using a reference model that is transformed into the mean shape. Visualization of 3D shape deformation of the reference model can be exported as video clips. The input into the module is a folder path containing a number of landmark files stored in Slicer’s fcsv format and optionally a 3D model and accompanying set of landmarks to be used as reference model in 3D visualization of PCA results. Aesthetics (label shape, text size etc) of the morphospace plots (aka PC scatter plot) can be further customized using the `Plots` module of Slicer.

### USAGE
#### Setup analysis:
This section of the module runs the GPA and PCA analysis on a directory of landmark files. For data sets with a large number of landmarks, please expect running this step to take several minutes.

* __Select Landmark Files:__ Use file dialog box to highlight and select samples to be included in the analysis. The files can be `.fcsv` or `.mrk.json` format. There should be one  file per subject. Filenames are used as subject IDs in analysis. Selected files will be displayed in the table below the *View Selected Files*.

* __Output directory prefix:__ Use the output directory field to select the directory where the results will be written. Each time the `GPA` module is run, a new timestamped results folder is created in this directory to prevent results from being overwritten. Please ensure that you have write access to the specified directory. Output folder will contain a log file that lists the files and the settings used in the analysis. This file can be parsed by convenience function [_log_parser.R_ ](https://raw.githubusercontent.com/muratmaga/SlicerMorph_Rexamples/main/log_parser.R) for further analysis in R.

* __Exclude landmarks:__ Optionally, landmarks can be excluded from analysis. Please enter the number of each landmark to exclude, separated by commas (example: 25,27,29). If all landmarks will be used, this field can be left empty.

* __Skip Scaling:__ Option to skip the scaling step in the GPA. Useful to keep the physical scale of the data.

* __Slide surface semi-landmarks:__ If checked, points marked as semi-landmarks are slid within their local surface tangent planes during the superimposition. Points are designated by the `description` field of the control point: `Semi` marks a sliding semi-landmark, anything else (including an empty description) is treated as a fixed landmark. The designation must be consistent across all subjects; if it is not, the module will ask you how to proceed. If no point is marked `Semi`, sliding cannot run and the analysis stops with a message rather than silently running a standard GPA. Sliding requires centroid-size scaling, so it cannot be combined with __Use Boas coordinates__ — if both are selected, the module falls back to scaled GPA and notes this in the log.

* __Sliding criterion:__ Enabled only when sliding is on. Selects what the sliding step minimizes: __Bending energy__ minimizes the thin-plate-spline bending energy relative to the mean shape (this is the default, and corresponds to `ProcD = FALSE` in geomorph), or __Procrustes distance__ slides points to minimize the Procrustes distance to the mean shape (`ProcD = TRUE`).

* __Keep semi-landmarks on the surface (needs models):__ Enabled only when sliding is on. If checked, each subject's semi-landmarks slide on that subject's own model: the tangent plane at each point comes from the model's surface normal, and after every sliding step the slid points are projected back onto the model (Gunz et al. 2005). If unchecked, sliding follows geomorph, where tangent planes are estimated from neighboring landmarks and slid points can leave the surface.

* __Models folder:__ Enabled only when __Keep semi-landmarks on the surface__ is checked, and required then. The folder must hold one model per subject, named like its landmark file (`A_J.mrk.json` pairs with `A_J.ply`; `.ply`, `.vtk`, `.vtp`, `.stl` and `.obj` are read). Names must match exactly, including letter case. If a landmark file has no model, or more than one, the analysis stops and lists them; extra models in the folder are ignored. Models must be in the same coordinate frame as the landmarks (as when the landmarks were placed on those models in Slicer); if the semi-landmarks lie far from their models, the analysis stops with a message. Models are read one at a time as the sliding needs them, so large samples do not need to fit in memory. The slid landmarks are saved in a `slid_landmarks` folder inside the output folder, one `.mrk.json` file per subject with the same name as its input file (`.fcsv` inputs are also saved as `.mrk.json`). Each file is the input file with only the semi-landmark positions replaced by their slid positions on the subject's model; fixed and excluded landmarks, labels and descriptions are unchanged.

* __Execute GPA + PCA:__ Initiates the GPA and also calculates the major axis of shape variaiton using PCA decomposition. PCA may take up to few minutes for large datasets.

* __View Output Folder:__ Pops up a file browser and shows the contents of specified output folder.

#### Load previous analysis
As an alternative to running the GPA and PCA analysis, the module can be used to browse and visulize the results from a previous run of the module.

* __Results directory:__ Use the directory selector to choose the output results folder generated by a previous run of the `GPA` module. This folder name will include a timestamp documenting the date/time of the analysis.

#### Mean shape plot options
This section provides options for quickly and easily interacting with the display of the Procrustes mean shape without leaving the `GPA` module. If there is a warped display of the mean shape in the second 3D viewer, it will also control the display properties for this model. If a more customized display is needed, more display properties are available in the `Markups` module.

* __Mean shape visibility:__ Toggle the visibility of the mean shape landmark points.

* __Mean point label visibility:__ Toggle the visibility of the mean shape landmark names.

* __Mean shape color:__ Select a new color for the mean shape landmark points.

* __Mean shape glyph scale:__ Adjust the scale of the mean shape landmark points.

#### Landmark variance plot options
This section creates a visualization of the Procrustes distance variance at each point in mean shape, displayed in the 3D viewer. The visualizations are scaled by the size of the mean shape for visibility, and should be used assess relative, rather than absolute variance. Each landmark point is assigned a unique, randomlu assigned color that is not associated with the magnitude of variance.

* __Ellipse type:__ The variance is plotted as an ellipse at each point with the radius in each dimension corresponding to the amount of variance along that axis.

* __Sphere type:__ The variance is plotted as a sphere at each point with a radius dertermined by the average variance across three dimensions.

* __Point cloud:__ Plots GPA aligned landmark coordinates for the entire data set as a point cloud.

#### PCA scatter plot options
This section creates a 2D scatter plot of two selected principal component scores in the Plot Viewer. The menu options are used to select the principal components on each axis, or optionally group subjects using factor data.

* __X Axis:__ Select the PC on the X-axis.

* __Y Axis:__ Select the PC on the Y-axis.

* __Factor name:__ Input the title of the factor to be added. Click `Add factor data` to display a table with the factor added as a column header. Input the factor data under this header.

* __Select factor:__ To group subjects in the PC scatter plot using the input factor data, select a factor from the dropdown menu. Each factor grouping will be displayed in the PC scatter plot with a unique, random color.

#### Lollipop plot options
This section creates a visualization of the eigenvectors associated with each principal component in the 3D viewer. This vector indicates how the mean shape will change along the positive values of the selected PC. Between one and three PC vectors can be displayed simultaneously.

* __Vector one: red__ Select the first PC, which will be displayed in red.

* __Vector two: green__ Optionally select an additional PC that will be displayed in green.

* __Vector three: blue__ Optionally select an additional PC that will be displayed in blue.

* __Lollipop 2D projection__ Option to project the vector visualization from the 3D viewer to a 2D view.

#### Setup interactive visualization
This section sets up an interactive visualization demonstrating how selected principal components impact the mean shape. The visualization can be shown using only the Procrustes mean shape calculated in the first step of the `GPA` module, which requires no additional data. Alternatively, the impact of each PC can be shown on a reference model. This option requires a representative 3D model with and a corresponding landmark file. When the interactive visualization has been set up, a the mean shape or reference model that will be warped by the PCs is displayed in the second 3D viewer.

* __Mean shape visualization__ This option selects the default visualization, which displays the impact of the PCs on the mean shape landmarks only.

* __3D model visualization__ This option will set up the interactive visualization using a sample mesh to show the impact of the PCs, if a model and corresponding landmark file are loaded.

* __Specify reference model__ If the `3D model visualization` option was chosen, this field is used to select the model. Supported model filetypes include: `.ply`, `.stl`, `.obj`, `.vtk`, `.vtp`, `.orig`, `.g`, and `.byu`.

* __Specify landmark set for selected model__ If the `3D model visualization` option was chosen, this field is used to select the `.fcsv` file containing the model's corresponding landmarks.

#### PCA visualization parameters
This section allows the user to visualize the influence of select principal components on the mean shape landmarks or reference model displayed the second 3D viewer. The original mean shape or model remains in the first 3D viewer for comparison. The PC selectors allow up to two PCs to be selected and their influence to be modulated in both the positive and negative direction interactively using the slider bars.

* __PC Selector One__ Select the first principal component and scaling factor.

* __PC Selector Two__ Optionally select the second principal component and scaling factor.

#### Create animation of PC warping
This section allows the user to capture a PC deformation as an animation. The animation created can be exported using the `Screen Capture` module, which supports several video export formats, including `mp4`.

* __Start recording__ Begins recording the warping applied to the mean shape landmarks or reference model.

* __Stop recording__  Ends recording the warping applied to the mean shape landamrks or reference model.

### SEMI-LANDMARK SLIDING AND ACKNOWLEDGMENT OF GEOMORPH
Sliding of surface semi-landmarks during superimposition is a faithful Python port of the sliding
algorithm in the R package [**geomorph**](https://github.com/geomorphR/geomorph) (Adams, Collyer,
Kaliontzopoulou & Baken), which is the reference implementation it was ported from — specifically
`gpagen()` and its supporting routines. Both of geomorph's sliding criteria are provided, and the
implementation has been validated to reproduce geomorph 4.0.10 to machine precision (~1e-15) on
test data, for both criteria. Full attribution, the list of ported routines, and the underlying
method references (Bookstein 1997; Gunz et al. 2005; Rohlf 2010) are documented in the header of
`GPA/Support/gpa_lib.py`. geomorph is distributed under the GPL; please cite geomorph alongside
SlicerMorph if you use this option.

Sliding on the models (__Keep semi-landmarks on the surface__) is SlicerMorph code, not part of
the geomorph port. With the surface option off, sliding is the geomorph port unchanged.

### LIMITATIONS
By design, this module slides *surface* semi-landmarks only. Sliding along curves is a deliberate
non-goal and is not offered; if your analysis requires curve sliders, use the R/geomorph package
for the superimposition.

### TUTORIAL
For more information how to use the module, please see:

1. [GPA Basics](https://github.com/SlicerMorph/Tutorials/tree/main/GPA_1)
2. [GPA Exploring morphospaces](https://github.com/SlicerMorph/Tutorials/tree/main/GPA_2)
3. [GPA Exporing Data to R](https://github.com/SlicerMorph/Tutorials/tree/main/GPA_3)

There are also video tutorials available. Note that while the UI might be slightly different, the functionality is the same:
1. [Basics of GPA](https://www.youtube.com/watch?v=FCeZ2J5Uvcw&t=215s)
2. [Visualizing shape deformation with a reference model:](https://www.youtube.com/watch?v=hMMR9GChek8&t=240s)
3. [Recording shape deformations as an animation:](https://www.youtube.com/watch?v=gtHqhqaKeCU)





