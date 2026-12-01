import json
import logging
import os
import time
import qt
import vtk
import ctk
import slicer
from slicer.ScriptedLoadableModule import *
from slicer.util import VTKObservationMixin

import math
import numpy as np
import scipy.linalg as sp
from vtk.util import numpy_support

#
# PlaceLandmarkGrid
#

class PlaceLandmarkGrid(ScriptedLoadableModule):
    """Uses ScriptedLoadableModule base class, available at:
    https://github.com/Slicer/Slicer/blob/main/Base/Python/slicer/ScriptedLoadableModule.py
    """

    def __init__(self, parent):
        ScriptedLoadableModule.__init__(self, parent)
        self.parent.title = "PlaceLandmarkGrid"
        self.parent.categories = ["SlicerMorph.Geometric Morphometrics"]
        self.parent.dependencies = []
        self.parent.contributors = ["Sara Rolfe (SCRI), Murat Maga (SCRI, UW)"]
        self.parent.helpText = """
        This module places a grid of semi-landmark points that are snapped to a model.
        """
        # TODO: replace with organization, grant and thanks
        self.parent.acknowledgementText = """
        This module was developed by Sara Rolfe and Murat Maga for SlicerMorph. Development of SlicerMorph is supported by NSF grants 1759883 and 2301405 to Murat Maga.
        """

#
# PlaceLandmarkGridWidget
#

class PlaceLandmarkGridWidget(ScriptedLoadableModuleWidget, VTKObservationMixin):
    """Uses ScriptedLoadableModuleWidget base class, available at:
    https://github.com/Slicer/Slicer/blob/main/Base/Python/slicer/ScriptedLoadableModule.py
    """

    def __init__(self, parent=None):
        """
        Called when the user opens the module the first time and the widget is initialized.
        """
        ScriptedLoadableModuleWidget.__init__(self, parent)
        VTKObservationMixin.__init__(self)  # needed for parameter node observation
        self.logic = None
        extensionName = 'SurfaceMarkup'
        em = slicer.app.extensionsManagerModel()
        if not em.isExtensionInstalled(extensionName):
          if slicer.util.confirmOkCancelDisplay("PlaceLandmarkGrid requires installation of the SurfaceMarkup extension.\nClick OK to install and restart the application."):
            em.interactive = False  # prevent display of popups
            em.updateExtensionsMetadataFromServer(True, True)  # update extension metadata from server
            if not em.downloadAndInstallExtensionByName(extensionName, True, True):
              raise ValueError(f"Failed to install {extensionName} extension")
            else:
              slicer.util.restart()

    def cleanup(self):
        """
        Called when the widget is destroyed.
        """
        # Remove scene observer
        if hasattr(self, 'sceneCloseObserver'):
            slicer.mrmlScene.RemoveObserver(self.sceneCloseObserver)
        # Remove subject hierarchy observer
        if hasattr(self, 'observerTagDeleteGrid'):
            shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
            if shNode:
                shNode.RemoveObserver(self.observerTagDeleteGrid)
        self.removeLandmarkObservers()

    def setup(self):
        """
        Called when the user opens the module the first time and the widget is initialized.
        """
        ScriptedLoadableModuleWidget.setup(self)
        # set up tabs to split workflow
        tabsWidget = qt.QTabWidget()
        gridTab = qt.QWidget()
        gridTabLayout = qt.QFormLayout(gridTab)
        mergeTab = qt.QWidget()
        mergeTabLayout = qt.QFormLayout(mergeTab)

        tabsWidget.addTab(gridTab, "Place Grids")
        tabsWidget.addTab(mergeTab, "Manual Merge")
        transferTab = qt.QWidget()
        transferTabLayout = qt.QFormLayout(transferTab)
        tabsWidget.addTab(transferTab, "Template Transfer")

        self.layout.addWidget(tabsWidget)
        #
        # Parameters Area
        #
        parametersCollapsibleButton = ctk.ctkCollapsibleButton()
        parametersCollapsibleButton.text = "Grid Parameters"
        gridTabLayout.addWidget(parametersCollapsibleButton)

        # Layout within the dummy collapsible button
        parametersFormLayout = qt.QFormLayout(parametersCollapsibleButton)

        #
        # Select model
        #
        self.modelSelector = slicer.qMRMLNodeComboBox()
        self.modelSelector.nodeTypes = ["vtkMRMLModelNode"]
        self.modelSelector.selectNodeUponCreation = False
        self.modelSelector.addEnabled = False
        self.modelSelector.removeEnabled = False
        self.modelSelector.noneEnabled = True
        self.modelSelector.showHidden = False
        self.modelSelector.setMRMLScene( slicer.mrmlScene )
        parametersFormLayout.addRow("Model: ", self.modelSelector)

        #
        # Select fiducial
        #
        self.fiducialSelector = slicer.qMRMLNodeComboBox()
        self.fiducialSelector.nodeTypes = ["vtkMRMLMarkupsFiducialNode"]
        self.fiducialSelector.selectNodeUponCreation = False
        self.fiducialSelector.addEnabled = False
        self.fiducialSelector.removeEnabled = False
        self.fiducialSelector.noneEnabled = True
        self.fiducialSelector.showHidden = False
        self.fiducialSelector.setMRMLScene( slicer.mrmlScene )
        parametersFormLayout.addRow("Point list: ", self.fiducialSelector)

        #
        # Select active patch
        #
        self.gridSelector = qt.QComboBox()  #TODO: Make this a qMRMLSubjectHierarchyComboBox. For this it is needed to refactor how patches are stored. Also the SH folders will need to have an attribute for which the combobox can filter.
        self.gridSelector.addItem('None')
        parametersFormLayout.addRow("Active patch: ", self.gridSelector)

        #
        # set sample rate value
        #
        self.sampleRate = ctk.ctkDoubleSpinBox()
        self.sampleRate.singleStep = 2
        self.sampleRate.minimum = 3
        self.sampleRate.maximum = 100
        self.sampleRate.setDecimals(0)
        self.sampleRate.value = 5
        self.sampleRate.setToolTip("Select grid resolution")
        parametersFormLayout.addRow("Resolution for landmark grid:", self.sampleRate)

        #
        # flip normals checkbox
        #
        self.flipNormalsCheckBox = qt.QCheckBox()
        self.flipNormalsCheckBox.checked = False
        self.flipNormalsCheckBox.setToolTip("If checked, flip grid surface direction.")
        parametersFormLayout.addRow("Flip grid orientation", self.flipNormalsCheckBox)

        #
        # edge midpoints: locked unless this is checked (applies to all patches)
        #
        self.editMidPointsCheckBox = qt.QCheckBox()
        self.editMidPointsCheckBox.checked = False
        self.editMidPointsCheckBox.setToolTip("If checked, the midpoint of each patch edge can be dragged to bend that edge. These are per-specimen adjustments: they are not saved in templates, and moving a landmark re-centers the midpoints of the edges that end on it.")
        parametersFormLayout.addRow("Edit edge midpoints", self.editMidPointsCheckBox)
        self.resetMidPointsButton = qt.QPushButton("Reset edge midpoints")
        self.resetMidPointsButton.setToolTip("Put every edge midpoint of every patch back to the middle of its edge and rebuild all patches. This is the state a template gives.")
        self.resetMidPointsButton.enabled = False
        self.midPointStatusLabel = qt.QLabel("No edited midpoints")
        resetRow = qt.QHBoxLayout()
        resetRow.addWidget(self.resetMidPointsButton)
        resetRow.addWidget(self.midPointStatusLabel, 1)
        parametersFormLayout.addRow(resetRow)
        self.patchCheckLabel = qt.QLabel("")
        self.patchCheckLabel.setWordWrap(True)
        self.patchCheckLabel.setToolTip("Result of the placement checks run after a patch is built or rebuilt.")
        parametersFormLayout.addRow(self.patchCheckLabel)

        #
        # Advanced menu
        #
        advancedCollapsibleButton = ctk.ctkCollapsibleButton()
        advancedCollapsibleButton.text = "Advanced"
        advancedCollapsibleButton.collapsed = True
        parametersFormLayout.addRow(advancedCollapsibleButton)
        # Layout within the dummy collapsible button
        advancedFormLayout = qt.QFormLayout(advancedCollapsibleButton)

        #
        # Spatial filtering slider
        #
        self.projectionDistanceSlider = ctk.ctkSliderWidget()
        self.projectionDistanceSlider.singleStep = 0.01
        self.projectionDistanceSlider.minimum = 0
        self.projectionDistanceSlider.maximum = 1
        self.projectionDistanceSlider.value = 0.2
        self.projectionDistanceSlider.setToolTip("Set the projection factor as a percentage of image")
        advancedFormLayout.addRow("Set projection factor: ", self.projectionDistanceSlider)

        self.relaxationSlider = ctk.ctkSliderWidget()
        self.relaxationSlider.singleStep = 0.1
        self.relaxationSlider.minimum = 0
        self.relaxationSlider.maximum = 1
        self.relaxationSlider.value = 0.8
        self.relaxationSlider.setToolTip("Set the grid relaxation factor")
        advancedFormLayout.addRow("Set relaxation factor: ", self.relaxationSlider)

        self.iterationsSlider = ctk.ctkSliderWidget()
        self.iterationsSlider.singleStep = 10
        self.iterationsSlider.minimum = 0
        self.iterationsSlider.maximum = 500
        self.iterationsSlider.value = 100
        self.iterationsSlider.setToolTip("Set number of smoothing iterations for grid relaxation")
        advancedFormLayout.addRow("Set grid smoothing iterations: ", self.iterationsSlider)

        #
        # Create Grid Button
        #
        self.createGridButton = qt.QPushButton("Place new grid patch")
        self.createGridButton.toolTip = "Initiate placement of a new grid markup"
        self.createGridButton.enabled = False
        parametersFormLayout.addRow(self.createGridButton)

        #
        # Create Grid From Existing Points Button
        #
        self.createGridFromPointsButton = qt.QPushButton("Place new grid patch from existing points")
        self.createGridFromPointsButton.toolTip = "Initiate placement of a new grid markup from existing points"
        self.createGridFromPointsButton.enabled = False
        parametersFormLayout.addRow(self.createGridFromPointsButton)

        #
        # Spacer
        #
        spacerLabel = qt.QLabel("")
        spacerLabel.setFixedHeight(20)
        parametersFormLayout.addRow(spacerLabel)

        #
        # Create Template Button
        #
        self.createTemplateButton = qt.QPushButton("Create new template")
        self.createTemplateButton.toolTip = "Create new template from selected grid patch"
        self.createTemplateButton.enabled = False
        parametersFormLayout.addRow(self.createTemplateButton)

        #
        # Load Template Button
        #
        self.loadTemplateButton = qt.QPushButton("Load a template")
        self.loadTemplateButton.toolTip = "Load the selected template to the current model"
        self.loadTemplateButton.enabled = False
        parametersFormLayout.addRow(self.loadTemplateButton)

        #
        # Merge all patches
        #
        self.mergeAllButton = qt.QPushButton("Merge all patches")
        self.mergeAllButton.setToolTip("Make one point list from all patches and the selected point list. Patches that sit on landmarks of that list are merged exactly: each point on a shared edge is kept once and each corner is the landmark. Other patches are merged by distance, with the tolerance set in the Manual Merge tab.")
        self.mergeAllButton.enabled = False
        parametersFormLayout.addRow(self.mergeAllButton)
        self.mergeAllStatusLabel = qt.QLabel("")
        self.mergeAllStatusLabel.setWordWrap(True)
        parametersFormLayout.addRow(self.mergeAllStatusLabel)

        # Create logic class. Logic implements all computations that should be possible to run
        # in batch mode, without a graphical user interface.
        self.logic = PlaceLandmarkGridLogic()
        self.logic.activeOutline = None

        # Connections
        self.modelSelector.connect('currentNodeChanged(vtkMRMLNode*)', self.onSelect)
        self.gridSelector.connect('currentIndexChanged(int)', self.onSelectGrid)
        self.flipNormalsCheckBox.connect('stateChanged(int)', self.onResampleGrid)
        self.editMidPointsCheckBox.connect('toggled(bool)', self.onEditMidPointsToggled)
        self.resetMidPointsButton.connect('clicked(bool)', self.onResetMidPoints)
        InteractivePatch.midPointsEditable = False
        self.createGridButton.connect('clicked(bool)', self.onCreateGridButton)
        self.createGridFromPointsButton.connect('clicked(bool)', self.onCreateGridFromPointsButton)
        self.fiducialSelector.currentNodeChanged.connect(self.onFiducialNodeSelectionChanged)
        self.createTemplateButton.clicked.connect(self.onCreateTemplateButtonClicked)
        self.loadTemplateButton.clicked.connect(self.onLoadTemplateButtonClicked)
        self.mergeAllButton.connect('clicked(bool)', self.onMergeAllPatches)
        self.sampleRate.connect('valueChanged(double )', self.onSampleRateChanged)
        self.projectionDistanceSlider.connect('valueChanged(double )', self.onResampleGrid)

        # Track number of patches generated for naming
        self.patchCounter = -1
        self.patchList = []
        self.updatingGUI = False
        shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
        self.observerTagDeleteGrid = shNode.AddObserver(shNode.SubjectHierarchyItemAboutToBeRemovedEvent, self.deleteObservers)

        # Add observer for scene close events
        self.sceneCloseObserver = slicer.mrmlScene.AddObserver(slicer.mrmlScene.StartCloseEvent, self.onSceneClose)

        ################## Grid Tab
        #
        # Parameters Area
        #
        parametersGridCollapsibleButton = ctk.ctkCollapsibleButton()
        parametersGridCollapsibleButton.text = "Grid and point list viewers"
        mergeTabLayout.addRow(parametersGridCollapsibleButton)

        # Layout within the dummy collapsible button
        parametersGridFormLayout = qt.QFormLayout(parametersGridCollapsibleButton)

        #
        # Grid View
        #
        self.gridView = slicer.qMRMLSubjectHierarchyTreeView()
        self.gridView.setMRMLScene(slicer.mrmlScene)
        self.gridView.setMultiSelection(True)
        self.gridView.setAlternatingRowColors(True)
        self.gridView.setDragDropMode(qt.QAbstractItemView().DragDrop)
        self.gridView.setColumnHidden(self.gridView.model().transformColumn, True)
        self.gridView.sortFilterProxyModel().setNodeTypes(["vtkMRMLMarkupsGridSurfaceNode"])
        gridLabel = qt.QLabel("Grid Surface Nodes:")
        parametersGridFormLayout.addRow(gridLabel)
        parametersGridFormLayout.addRow(self.gridView)

        #
        # Markups View
        #
        self.markupsGridView = slicer.qMRMLSubjectHierarchyTreeView()
        self.markupsGridView.setMRMLScene(slicer.mrmlScene)
        self.markupsGridView.setMultiSelection(True)
        self.markupsGridView.setAlternatingRowColors(True)
        self.markupsGridView.setDragDropMode(qt.QAbstractItemView().DragDrop)
        self.markupsGridView.setColumnHidden(self.markupsGridView.model().transformColumn, True)
        self.markupsGridView.sortFilterProxyModel().setNodeTypes(["vtkMRMLMarkupsFiducialNode"])
        markupsLabel = qt.QLabel("Markups Nodes:")
        parametersGridFormLayout.addRow(markupsLabel)
        parametersGridFormLayout.addWidget(self.markupsGridView)

        #
        # Advanced menu
        #
        mergeAdvancedCollapsibleButton = ctk.ctkCollapsibleButton()
        mergeAdvancedCollapsibleButton.text = "Advanced"
        mergeAdvancedCollapsibleButton.collapsed = True
        parametersGridFormLayout.addRow(mergeAdvancedCollapsibleButton)
        # Layout within the dummy collapsible button
        mergeAdvancedFormLayout = qt.QFormLayout(mergeAdvancedCollapsibleButton)

        #
        # Merge tolerance slider
        #
        self.mergeToleranceSlider = ctk.ctkSliderWidget()
        self.mergeToleranceSlider.singleStep = 0.05
        self.mergeToleranceSlider.minimum = 0
        self.mergeToleranceSlider.maximum = 1
        self.mergeToleranceSlider.value = 0.25
        self.mergeToleranceSlider.setToolTip("Points from different grids are merged when they are closer than this fraction of the grid point spacing. Increase to remove more overlapping points; decrease to keep more.")
        mergeAdvancedFormLayout.addRow("Merge tolerance (fraction of grid spacing): ", self.mergeToleranceSlider)

        #
        # Merge Button
        #
        self.mergeGridButton = qt.QPushButton("Merge highlighted nodes")
        self.mergeGridButton.toolTip = "Generate a single point list from the selected nodes"
        self.mergeGridButton.enabled = False
        parametersGridFormLayout.addRow(self.mergeGridButton)

        # Connections
        self.mergeGridButton.connect('clicked(bool)', self.onMergeGridButton)
        self.gridView.connect('currentItemChanged(vtkIdType)', self.updateMergeGridButton)
        self.markupsGridView.connect('currentItemChanged(vtkIdType)', self.updateMergeGridButton)

        ################## Template transfer tab
        self.setupTransferTab(transferTabLayout)

    @vtk.calldata_type(vtk.VTK_INT)
    def onSampleRateChanged(self):
        if self.gridSelector.currentText == "None":
          return
        if self.sampleRate.value <= 1:
          self.sampleRate.value = 3
          qt.QMessageBox.critical(slicer.util.mainWindow(),
            'Warning', 'The minimum landmark grid resolution is 3x3')
        if self.sampleRate.value % 2 == 0:
          self.sampleRate.value += 1
          qt.QMessageBox.critical(slicer.util.mainWindow(),
            'Warning', 'The landmark grid resolution must be odd')
        self.onResampleGrid()

    def onSelect(self):
        self.createGridButton.enabled = self.modelSelector.currentNode() is not None
        self.createGridFromPointsButton.enabled = self.modelSelector.currentNode() is not None and self.fiducialSelector.currentNode() is not None
        self.loadTemplateButton.enabled = self.modelSelector.currentNode() is not None and self.fiducialSelector.currentNode() is not None

    def onSelectGrid(self):
        if self.gridSelector.currentText == "None":
          self.createTemplateButton.enabled = False
          return
        if not self.updatingGUI:
          try:
            newPatch = self.patchList[self.gridSelector.currentIndex - 1]
            self.updateCurrentPatch(newPatch)
            print("New patch: ", self.patchList[self.gridSelector.currentIndex - 1].name)
          except:
            qt.QMessageBox.critical(slicer.util.mainWindow(),
            'Invalid grid patch', 'The selected landmark grid patch is not valid. Select another patch.')
            self.gridSelector.setCurrentIndex(0)
        # Enable create template button after new grid is selected and model selector is not empty
        if self.modelSelector.currentNode() is not None and self.fiducialSelector.currentNode() is not None:
          self.createTemplateButton.enabled = self.gridSelector.currentIndex >= 0

    def onFiducialNodeSelectionChanged(self):
        """
        Checks when fiducial node selection changes.
        Enable/disable buttons: place new grid patch from existing points, load template and create new template based on whether fiducial and model nodes are selected.
        """
        self.createGridFromPointsButton.enabled = self.fiducialSelector.currentNode() is not None and self.modelSelector.currentNode() is not None
        self.loadTemplateButton.enabled = self.fiducialSelector.currentNode() is not None and self.modelSelector.currentNode() is not None
        self.createTemplateButton.enabled = self.fiducialSelector.currentNode() is not None and self.gridSelector.currentText != "None"

    def onCreateGridFromPointsButton(self):
        self.patchCounter += 1
        constraintNode = self.modelSelector.currentNode()
        self.outlineCurve = self.initializeNewCurve(constraintNode, self.patchCounter)
        # Add observer for curve completion
        observerTagPointAdded = self.outlineCurve.AddObserver(slicer.vtkMRMLMarkupsClosedCurveNode.PointPositionDefinedEvent, self.initializeInteractivePatch)
        self.logic.activeOutline = self.outlineCurve

    def onCreateGridButton(self):
        self.patchCounter += 1
        constraintNode = self.modelSelector.currentNode()
        self.outlineCurve = self.initializeNewCurve(constraintNode, self.patchCounter)
        slicer.modules.markups.toolBar().onPlacePointShortcut()

        # Add observer for curve completion
        observerTagPointAdded = self.outlineCurve.AddObserver(slicer.vtkMRMLMarkupsClosedCurveNode.PointPositionDefinedEvent, self.initializeInteractivePatch)
        self.logic.activeOutline = self.outlineCurve

    def onCreateTemplateButtonClicked(self):
        """
        Creates a template JSON file from the selected grid patch and fiducial node.
        """
        fiducialNode = self.fiducialSelector.currentNode()
        if not fiducialNode:
          qt.QMessageBox.critical(slicer.util.mainWindow(), 'Missing fiducial list', 'No fiducial list is selected. Please select one.')
          return
        # Get the number of landmarks from the selected fiducial node
        numberOfLandmarks = fiducialNode.GetNumberOfControlPoints()

        landmarkIndexesToPositions = {}
        # Get the landmark positions and indexes from the fiducial node
        for i in range(numberOfLandmarks):
          pos = np.zeros(3)
          fiducialNode.GetNthControlPointPosition(i, pos)
          landmarkID = fiducialNode.GetNthControlPointID(i)
          landmarkIndex = fiducialNode.GetNthControlPointIndexByID(landmarkID)
          landmarkIndexesToPositions[landmarkIndex] = pos

        # List to store all available grid patches
        allGridPatches = []

        # Iterate through the patch list and get all corner point nodes
        for i in range(self.patchCounter + 1):
          patch = self.patchList[i]

          cornerPointNodes = [patch.cornerPoint0, patch.cornerPoint1, patch.cornerPoint2, patch.cornerPoint3]
          cornerPointNamesToPositions = {}
          # Get the corner point positions from the four corner point nodes
          for cornerNode in cornerPointNodes:
            if cornerNode:
              pos = np.zeros(3)
              cornerNode.GetNthControlPointPosition(0, pos)
              cornerPointNamesToPositions[cornerNode.name] = pos

          # Dictionary to store the associations
          cornerNameToLandmarkIndexes = {}

          # Match corner point names to landmark indexes based on coordinates
          for cornerName, cornerPos in cornerPointNamesToPositions.items():
            for landmarkIndex, landmarkPos in landmarkIndexesToPositions.items():
              # Check if coordinates match exactly
              if np.allclose(cornerPos, landmarkPos):
                cornerNameToLandmarkIndexes[cornerName] = landmarkIndex
                break
            else:
              qt.QMessageBox.critical(slicer.util.mainWindow(),
              'Wrong position for corner point', f'No matching landmark found for {cornerName}. The corner point is not placed at a landmark position. Please recreate the grid patch.')
              return

          # Create list of associated landmark indexes in order: corner0, corner1, corner2, corner3
          associatedLandmarkIndexes = list(cornerNameToLandmarkIndexes.values())

          allGridPatches.append({
            "associated_landmark_indexes": associatedLandmarkIndexes,
            "grid_resolution": int(patch.resolution)
          })

        advancedSettings = {
          "projection_factor": self.projectionDistanceSlider.value,
          "relaxation_factor": self.relaxationSlider.value,
          "grid_smoothing_iterations": self.iterationsSlider.value
          }

        data = {
          "number_of_landmarks": numberOfLandmarks,
          "properties": advancedSettings,
          "patches": allGridPatches
        }

        # Save number of landmarks and corner points with associated landmarks to json
        jsonFilePath = qt.QFileDialog.getSaveFileName(slicer.util.mainWindow(), 'Export As JSON', 'template', 'JSON Files (*.json)')
        if not jsonFilePath:
          return  # User cancelled
        with open(jsonFilePath, 'w') as jsonFile:
          json.dump(data, jsonFile, indent=2)

    def onLoadTemplateButtonClicked(self):
        """
        Loads a template JSON file and applies it to the current model and fiducial node.
        """
        # Select template file
        jsonFilePath = qt.QFileDialog.getOpenFileName(slicer.util.mainWindow(), 'Load template', '', 'JSON Files (*.json)')
        if not jsonFilePath:
          return  # User cancelled

        # Load template file data
        with open(jsonFilePath) as jsonFile:
          data = json.load(jsonFile)
        requiredKeys = ["number_of_landmarks", "properties", "patches"]
        for key in requiredKeys:
          if key not in data:
            qt.QMessageBox.critical(slicer.util.mainWindow(), 'Key missing', f'File does not contain the required key: {key}. Make sure you are loading a valid template file.')
            return

        templateNumberOfLandmarks = data["number_of_landmarks"]
        advancedSettings = data["properties"]

        fiducialNode = self.fiducialSelector.currentNode()
        if not fiducialNode:
          qt.QMessageBox.critical(slicer.util.mainWindow(), 'Missing fiducial list', 'No fiducial list is selected. Please select one.')
          return

        # Iterate through each patch in the template
        for patchData in data["patches"]:
          associatedLandmarks = patchData["associated_landmark_indexes"]
          # Get the grid resolution for this patch (default to 5 if not specified for backward compatibility)
          patchResolution = patchData.get("grid_resolution", 5)
          # First, create new grid outline
          self.onCreateGridFromPointsButton()
          # Add landmarks from template - this will trigger grid creation
          self.logic.addLandmarksFromTemplateToGrid(associatedLandmarks, fiducialNode)
          # Update the resolution if it differs from what was just created
          if self.patchList:
            currentPatch = self.patchList[-1]  # Get the patch we just created
            if int(currentPatch.resolution) != patchResolution:
              self.sampleRate.value = patchResolution
              self.patch = currentPatch
              self.onResampleGrid()

        numberOfLandmarks = fiducialNode.GetNumberOfControlPoints()
        # Check if number of landmarks is the same
        if numberOfLandmarks != templateNumberOfLandmarks:
          qt.QMessageBox.critical(slicer.util.mainWindow(),
          'Landmark count mismatch', 'The number of landmarks are different in the template than the loaded specimen. Make sure the correct fiducial list is selected.')
          return

        self.setAdvancedSettingsFromTemplate(advancedSettings)

    def setAdvancedSettingsFromTemplate(self, advancedSettings):
        """
        Sets the advanced settings sliders based on the given data.
        """
        # Order of properties: projection factor, relaxation factor, grid smoothing iterations
        projectionFactor = advancedSettings['projection_factor']
        relaxation = advancedSettings['relaxation_factor']
        iterations = advancedSettings['grid_smoothing_iterations']

        self.projectionDistanceSlider.value = projectionFactor
        self.relaxationSlider.value = relaxation
        self.iterationsSlider.value = iterations

    def initializeNewCurve(self, constraintNode, patchCount):
        curve = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsClosedCurveNode", f"gridOutline_{patchCount}")
        curve.AddNControlPoints(4, "outline", (0,0,0) )
        curve.UnsetAllControlPoints()
        curve.SetFixedNumberOfControlPoints(True)
        curve.SetCurveTypeToLinear()
        curve.SetAndObserveSurfaceConstraintNode(constraintNode)
        curve.SetSurfaceConstraintMaximumSearchRadiusTolerance(.75)
        curve.GetDisplayNode().SetSelectedColor(0,1,0)
        curve.GetDisplayNode().SetGlyphScale(3.2)
        return curve

    def onResampleGrid(self):
      if self.outlineCurve.GetNumberOfControlPoints() != 4:
        print("Please finish placing grid outline with 4 points")
        return
      gridResolution = int(self.sampleRate.value)
      flipNormalsFlag = self.flipNormalsCheckBox.checked
      #if not self.patch.hasGrid:
      self.patch.initializeGrid(gridResolution)
      self.logic.placeGrid(gridResolution, self.patch)
      self.logic.relaxGrid(self.patch.gridNode, self.patch.constraintNode, gridResolution, self.relaxationSlider.value, int(self.iterationsSlider.value))
      self.logic.projectPatch(self.patch.constraintNode, self.patch.gridNode, self.patch.gridModel, self.projectionDistanceSlider.value, flipNormalsFlag)
      self.logic.pinBoundary(self.patch)

    def onSampleGrid(self):
      if self.outlineCurve.GetNumberOfControlPoints() != 4:
        print("Please finish placing grid outline with 4 points")
        return
      gridResolution = int(self.sampleRate.value)
      flipNormalsFlag = self.flipNormalsCheckBox.checked
      #if not self.patch.hasGrid:
      self.patch.initializeGrid(gridResolution)
      self.logic.placeGrid(gridResolution, self.patch)
      self.logic.relaxGrid(self.patch.gridNode, self.patch.constraintNode, gridResolution, self.relaxationSlider.value, int(self.iterationsSlider.value))
      self.logic.projectPatch(self.patch.constraintNode, self.patch.gridNode, self.patch.gridModel, self.projectionDistanceSlider.value, flipNormalsFlag)
      self.logic.pinBoundary(self.patch)

      # curve event handling
      observerTagGridCorner0 = self.patch.cornerPoint0.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)
      observerTagGridCorner1 = self.patch.cornerPoint1.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)
      observerTagGridCorner2 = self.patch.cornerPoint2.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)
      observerTagGridCorner3 = self.patch.cornerPoint3.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)

      observerTagGridMid0 = self.patch.midPoint0.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.onMidPointMoved)
      observerTagGridMid1 = self.patch.midPoint1.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.onMidPointMoved)
      observerTagGridMid2 = self.patch.midPoint2.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.onMidPointMoved)
      observerTagGridMid3 = self.patch.midPoint3.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.onMidPointMoved)

    def refreshGrid(self, caller, eventId):
      self.patch.gridNode.LockedOff()
      gridResolution = int(self.patch.resolution)
      flipNormalsFlag = self.flipNormalsCheckBox.checked
      self.patch.gridNode.RemoveAllControlPoints()
      self.patch.gridNode.SetGridResolution(gridResolution,gridResolution)
      self.patch.gridModel = self.patch.gridNode.GetOutputSurfaceModelNode()
      self.logic.placeGrid(gridResolution, self.patch)
      self.patch.gridNode.SetOutputSurfaceModelNodeID(self.patch.gridModel.GetID())
      self.logic.relaxGrid(self.patch.gridNode, self.patch.constraintNode, gridResolution, self.relaxationSlider.value, int(self.iterationsSlider.value))
      self.logic.projectPatch(self.patch.constraintNode, self.patch.gridNode, self.patch.gridModel, self.projectionDistanceSlider.value, flipNormalsFlag)
      self.logic.pinBoundary(self.patch)
      self.patch.gridModel.SetDisplayVisibility(False)
      self.patch.gridNode.LockedOn()

    def initializeInteractivePatch(self, caller, eventId):
      if self.outlineCurve.GetNumberOfDefinedControlPoints() != 4:
        return
      self.updatingGUI = True
      self.logic = PlaceLandmarkGridLogic()
      gridName = "gridPatch_" + str(self.patchCounter)
      constraintNode = self.modelSelector.currentNode()
      self.patch = InteractivePatch(self.outlineCurve, constraintNode, str(self.patchCounter))
      self.patch.outlineCurve = self.outlineCurve
      self.updatingNodesActive = False
      if self.gridSelector.currentIndex>0:
        lastPatch = self.patchList[self.gridSelector.currentIndex-1]
        lastPatch.setLockPatch(True)
      self.patchList.append(self.patch)
      self.gridSelector.addItem(self.patch.name)
      self.gridSelector.setCurrentText(self.patch.name)
      self.outlineCurve.SetDisplayVisibility(False)
      self.outlineCurve.HideFromEditorsOn()
      self.logic.activeOutline = None
      self.updatingGUI = False
      self.linkPatchToLandmarks(self.patch)
      self.onSampleGrid()
      self.updateMidPointStatus()
      self.updatePatchChecks()

    def onMidPointMoved(self, caller, eventId=None):
      """
      An edge midpoint was moved. If other patches share that edge (same two landmarks), their midpoint is moved
      to the same place, so the edge stays one curve for all of them. All affected patches are then rebuilt.
      """
      owner = None
      for patch in self.patchList:
        midPoints = (patch.midPoint0, patch.midPoint1, patch.midPoint2, patch.midPoint3)
        for edge in range(4):
          if midPoints[edge] is caller or midPoints[edge].GetID() == caller.GetID():
            owner = (patch, edge)
      if owner is None:
        return []
      patch, edge = owner
      for linkedPatch in self.patchList:
        linkedPatch.updateLandmarkIndexes()
      affected = [patch]
      position = caller.GetNthControlPointPosition(0)
      if getattr(patch, "landmarkIndexes", None):
        edgeKey = {patch.landmarkIndexes[edge], patch.landmarkIndexes[(edge+1) % 4]}
        for other in self.patchList:
          if other is patch or not getattr(other, "landmarkIndexes", None) or other.landmarkNode.GetID() != patch.landmarkNode.GetID():
            continue
          for otherEdge in range(4):
            if {other.landmarkIndexes[otherEdge], other.landmarkIndexes[(otherEdge+1) % 4]} == edgeKey:
              (other.midPoint0, other.midPoint1, other.midPoint2, other.midPoint3)[otherEdge].SetNthControlPointPosition(0, position)
              other.midPointEdited[otherEdge] = True
              affected.append(other)
      patch.midPointEdited[edge] = True
      self.transferDirty = True
      self.rebuildPatches(affected)
      self.updateMidPointStatus()
      return [p.name for p in affected]

    def rebuildPatches(self, patches):
      """
      Recompute the grids of the given patches, then redraw once. Nothing else is processed while this runs,
      so a second request cannot start in the middle of the first.
      """
      currentPatch = self.patch
      qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
      slicer.app.pauseRender()
      try:
        for patch in patches:
          self.patch = patch
          self.refreshGrid(None, None)
      finally:
        self.patch = currentPatch
        slicer.app.resumeRender()
        qt.QApplication.restoreOverrideCursor()
      self.updatePatchChecks()

    def onEditMidPointsToggled(self, checked):
      InteractivePatch.midPointsEditable = bool(checked)
      for patch in self.patchList:
        patch.setLockPatch(patch is not self.patch)

    def onResetMidPoints(self):
      for patch in self.patchList:
        patch.resetMidPoints()
      self.rebuildPatches(list(self.patchList))
      self.updateMidPointStatus()
      self.transferDirty = True

    def updateMidPointStatus(self):
      edited = [patch.name for patch in self.patchList if any(patch.midPointEdited)]
      self.resetMidPointsButton.enabled = bool(edited)
      self.mergeAllButton.enabled = any(patch.hasGrid for patch in self.patchList)
      self.midPointStatusLabel.text = ("Edited midpoints on: " + ", ".join(edited)) if edited else "No edited midpoints"

    def removeLandmarkObservers(self):
      for nodeID, tags in getattr(self, "landmarkObserverTags", {}).items():
        node = slicer.mrmlScene.GetNodeByID(nodeID)
        if node:
          for tag in tags:
            node.RemoveObserver(tag)
      self.landmarkObserverTags = {}
      if hasattr(self, "landmarkTimer"):
        self.landmarkTimer.stop()

    def updatePatchChecks(self):
      """
      Check how well every patch was placed and show anything that needs the user's attention.
      """
      lines = []
      for patch in self.patchList:
        try:
          reasons = patchQuality(patch)[1]
        except Exception as e:
          logging.warning(f"PlaceLandmarkGrid: could not check {patch.name}: {e}")
          lines.append(f"{patch.name}: could not be checked ({e})")
          continue
        for reason in reasons:
          lines.append(f"{patch.name}: {reason}")
          logging.warning(f"PlaceLandmarkGrid: {patch.name}: {reason}")
      self.patchCheckLabel.text = "\n".join(lines) if lines else ("Patch checks: no problems found" if self.patchList else "")
      if getattr(self, "transferCurrent", None) and getattr(self, "transferDirty", False):
        # the open specimen was changed: show the new check result in the Template Transfer tab too
        self.transferStatusLabel.text = "{} (changed, not saved yet): {}".format(self.transferCurrent, "; ".join(lines) if lines else "no problems found")
      return lines

    def linkPatchToLandmarks(self, patch):
      """
      Remember which landmark each corner of the patch sits on, so the patch can follow the landmarks when they are moved.
      """
      patch.landmarkNode = None
      patch.landmarkIndexes = None
      landmarkNode = self.fiducialSelector.currentNode()
      if not landmarkNode or landmarkNode.GetNumberOfControlPoints() == 0:
        return
      landmarks = slicer.util.arrayFromMarkupsControlPoints(landmarkNode)
      indexes = []
      for cornerNode in (patch.cornerPoint0, patch.cornerPoint1, patch.cornerPoint2, patch.cornerPoint3):
        distances = np.linalg.norm(landmarks - np.array(cornerNode.GetNthControlPointPosition(0)), axis=1)
        closest = int(distances.argmin())
        if distances[closest] > 1e-4:
          return
        indexes.append(closest)
      patch.landmarkNode = landmarkNode
      patch.landmarkIndexes = indexes
      patch.landmarkIDs = [landmarkNode.GetNthControlPointID(index) for index in indexes]
      patch.setLockPatch(False)
      if not hasattr(self, "landmarkObserverTags"):
        self.landmarkObserverTags = {}
      if landmarkNode.GetID() not in self.landmarkObserverTags:
        self.landmarkObserverTags[landmarkNode.GetID()] = [
          landmarkNode.AddObserver(slicer.vtkMRMLMarkupsNode.PointStartInteractionEvent, self.onLandmarkDragStart),
          landmarkNode.AddObserver(slicer.vtkMRMLMarkupsNode.PointEndInteractionEvent, self.onLandmarkDragEnd),
          landmarkNode.AddObserver(slicer.vtkMRMLMarkupsNode.PointModifiedEvent, self.onLandmarkModified)]

    def onLandmarkDragStart(self, caller, eventId=None):
      self.landmarkDragging = True

    def onLandmarkDragEnd(self, caller, eventId=None):
      self.landmarkDragging = False
      self.scheduleLandmarkRebuild(caller)

    def onLandmarkModified(self, caller, eventId=None):
      if not getattr(self, "landmarkDragging", False):  # while dragging, wait for the release
        self.scheduleLandmarkRebuild(caller)

    def scheduleLandmarkRebuild(self, caller):
      """
      Rebuild shortly after a landmark stops moving. The rebuild is not done inside the event itself: Slicer may
      still be finishing the move (for example snapping the point to the surface) when the event arrives.
      """
      if not hasattr(self, "landmarkTimer"):
        self.landmarkTimer = qt.QTimer()
        self.landmarkTimer.setSingleShot(True)
        self.landmarkTimer.connect("timeout()", self.onLandmarkTimer)
      self.landmarkTimerNodeID = caller.GetID()
      self.landmarkTimer.start(200)

    def onLandmarkTimer(self):
      landmarkNode = slicer.mrmlScene.GetNodeByID(self.landmarkTimerNodeID)
      if landmarkNode:
        self.onLandmarkMoved(landmarkNode)

    def onLandmarkMoved(self, caller, eventId=None):
      """
      A landmark was moved: rebuild every patch that has a corner on a moved landmark.
      All patches are recomputed first and the views are redrawn once at the end.
      """
      qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)  # show the user that Slicer is busy
      slicer.app.pauseRender()
      try:
        return self.rebuildPatchesForLandmarks(caller)
      finally:
        slicer.app.resumeRender()
        qt.QApplication.restoreOverrideCursor()

    def rebuildPatchesForLandmarks(self, caller):
      currentPatch = self.patch
      rebuilt = []
      for patch in list(self.patchList):
        if getattr(patch, "landmarkNode", None) is None or patch.landmarkNode.GetID() != caller.GetID():
          continue
        if not patch.updateLandmarkIndexes():
          logging.warning("PlaceLandmarkGrid: a corner landmark of %s was deleted; the patch no longer follows the landmarks." % patch.name)
          patch.landmarkNode = None
          patch.landmarkIndexes = None
          continue
        cornerNodes = (patch.cornerPoint0, patch.cornerPoint1, patch.cornerPoint2, patch.cornerPoint3)
        positions = [np.array(caller.GetNthControlPointPosition(index)) for index in patch.landmarkIndexes]
        moved = [k for k in range(4) if np.linalg.norm(positions[k] - np.array(cornerNodes[k].GetNthControlPointPosition(0))) > 1e-6]
        if not moved:
          continue
        try:
          patch.rebuildSurface(positions)
          for k in moved:
            cornerNodes[k].SetNthControlPointPosition(0, positions[k])
          self.patch = patch
          self.refreshGrid(None, None)
          rebuilt.append(patch.name)
        except Exception:
          import traceback
          logging.error(f"PlaceLandmarkGrid: could not rebuild {patch.name} after a landmark moved: {traceback.format_exc()}")
      self.patch = currentPatch
      if rebuilt:
        self.transferDirty = True
      self.updateMidPointStatus()
      self.updatePatchChecks()
      logging.info("PlaceLandmarkGrid: rebuilt %s after landmark move" % rebuilt)
      return rebuilt

    #
    # Template transfer: apply a template to a folder of specimens, then review and adjust them one at a time
    #
    TRANSFER_MODEL_EXTENSIONS = (".ply", ".obj", ".vtk", ".vtp", ".stl")
    TRANSFER_LANDMARK_EXTENSIONS = (".mrk.json", ".fcsv")
    TRANSFER_COLORS = {"ok": "#2e7d32", "flagged": "#e65100", "error": "#c62828", "not processed": "#757575"}

    def setupTransferTab(self, transferTabLayout):
      inputsButton = ctk.ctkCollapsibleButton()
      inputsButton.text = "Template and folders"
      transferTabLayout.addRow(inputsButton)
      inputsLayout = qt.QFormLayout(inputsButton)
      self.transferTemplatePath = ctk.ctkPathLineEdit()
      self.transferTemplatePath.filters = ctk.ctkPathLineEdit.Files
      self.transferTemplatePath.nameFilters = ["Template (*.json)"]
      self.transferTemplatePath.setToolTip("Template file made with 'Create template' in the Place Grids tab.")
      inputsLayout.addRow("Template: ", self.transferTemplatePath)
      self.transferModelDir = ctk.ctkPathLineEdit()
      self.transferModelDir.filters = ctk.ctkPathLineEdit.Dirs
      self.transferModelDir.setToolTip("Folder with one model file per specimen.")
      inputsLayout.addRow("Models folder: ", self.transferModelDir)
      self.transferLandmarkDir = ctk.ctkPathLineEdit()
      self.transferLandmarkDir.filters = ctk.ctkPathLineEdit.Dirs
      self.transferLandmarkDir.setToolTip("Folder with one landmark file per specimen, with the same file name as its model.")
      inputsLayout.addRow("Landmarks folder: ", self.transferLandmarkDir)
      self.transferOutputDir = ctk.ctkPathLineEdit()
      self.transferOutputDir.filters = ctk.ctkPathLineEdit.Dirs
      self.transferOutputDir.setToolTip("Folder for the results: merged_landmarks (one file per specimen), records (what was moved, for reopening) and transfer_report.csv. Must be different from the landmarks folder; the input files are never changed.")
      inputsLayout.addRow("Output folder: ", self.transferOutputDir)
      self.transferScanButton = qt.QPushButton("Find specimens")
      self.transferScanButton.setToolTip("List the specimens that have both a model and a landmark file, with the status of any earlier results in the output folder.")
      inputsLayout.addRow(self.transferScanButton)

      specimensButton = ctk.ctkCollapsibleButton()
      specimensButton.text = "Specimens"
      transferTabLayout.addRow(specimensButton)
      specimensLayout = qt.QVBoxLayout(specimensButton)
      self.transferFlaggedOnlyCheckBox = qt.QCheckBox("Show only specimens that need attention")
      specimensLayout.addWidget(self.transferFlaggedOnlyCheckBox)
      self.transferTable = qt.QTableWidget(0, 4)
      self.transferTable.setHorizontalHeaderLabels(["Specimen", "Status", "Reviewed", "Notes"])
      self.transferTable.setSelectionBehavior(qt.QAbstractItemView.SelectRows)
      self.transferTable.setSelectionMode(qt.QAbstractItemView.SingleSelection)
      self.transferTable.setEditTriggers(qt.QAbstractItemView.NoEditTriggers)
      self.transferTable.horizontalHeader().setStretchLastSection(True)
      self.transferTable.setMinimumHeight(220)
      specimensLayout.addWidget(self.transferTable)
      reviewRow = qt.QHBoxLayout()
      self.transferOpenButton = qt.QPushButton("Open selected")
      self.transferOpenButton.setToolTip("Show the selected specimen with its patches. A specimen that was already processed comes back as it was saved.")
      self.transferNextButton = qt.QPushButton("Next")
      self.transferNextButton.setToolTip("Open the next specimen in the list.")
      self.transferNextFlaggedButton = qt.QPushButton("Next needing attention")
      self.transferNextFlaggedButton.setToolTip("Open the next specimen that is flagged or failed and has not been reviewed.")
      self.transferSaveButton = qt.QPushButton("Save")
      self.transferSaveButton.setToolTip("Save the merged landmarks of the open specimen, with any landmarks or midpoints you moved, and mark it reviewed.")
      for button in (self.transferOpenButton, self.transferNextButton, self.transferNextFlaggedButton, self.transferSaveButton):
        reviewRow.addWidget(button)
      specimensLayout.addLayout(reviewRow)
      batchRow = qt.QHBoxLayout()
      self.transferRunAllButton = qt.QPushButton("Process all unprocessed")
      self.transferRunAllButton.setToolTip("Apply the template to every specimen that has no result yet and save it, without stopping for review.")
      self.transferStopButton = qt.QPushButton("Stop")
      self.transferStopButton.enabled = False
      batchRow.addWidget(self.transferRunAllButton)
      batchRow.addWidget(self.transferStopButton)
      specimensLayout.addLayout(batchRow)
      self.transferStatusLabel = qt.QLabel("")
      self.transferStatusLabel.setWordWrap(True)
      specimensLayout.addWidget(self.transferStatusLabel)

      self.transferSpecimens = {}
      self.transferCurrent = None
      self.transferNodes = []
      self.transferDirty = False
      self.transferStopRequested = False
      self.transferOriginalLandmarks = None
      self.transferOpenStatus = ("error", ["no specimen open"])
      self.transferScanButton.connect('clicked(bool)', self.onTransferScan)
      self.transferFlaggedOnlyCheckBox.connect('toggled(bool)', self.refreshTransferTable)
      self.transferOpenButton.connect('clicked(bool)', self.onTransferOpenSelected)
      self.transferNextButton.connect('clicked(bool)', self.onTransferNext)
      self.transferNextFlaggedButton.connect('clicked(bool)', self.onTransferNextFlagged)
      self.transferSaveButton.connect('clicked(bool)', self.onTransferSave)
      self.transferRunAllButton.connect('clicked(bool)', self.onTransferRunAll)
      self.transferStopButton.connect('clicked(bool)', self.onTransferStop)
      self.transferTable.connect('cellDoubleClicked(int,int)', self.onTransferOpenSelected)
      self.updateTransferButtons()

    def transferRecordPath(self, name):
      return os.path.join(self.transferOutputDir.currentPath, "records", name + ".transfer.json")

    def transferMergedPath(self, name):
      # the merged landmark files are alone in their folder, so the folder can be given to GPA as it is
      return os.path.join(self.transferOutputDir.currentPath, "merged_landmarks", name + ".mrk.json")

    def transferPathsProblem(self):
      """A message if the template and folders are not usable, otherwise None."""
      if not os.path.isfile(self.transferTemplatePath.currentPath):
        return "Select a template file."
      for label, path in (("models", self.transferModelDir.currentPath), ("landmarks", self.transferLandmarkDir.currentPath), ("output", self.transferOutputDir.currentPath)):
        if not os.path.isdir(path):
          return "Select the %s folder." % label
      if os.path.realpath(self.transferOutputDir.currentPath) == os.path.realpath(self.transferLandmarkDir.currentPath):
        return "The output folder must be different from the landmarks folder."
      return None

    def onTransferScan(self):
      problem = self.transferPathsProblem()
      if problem:
        self.transferStatusLabel.text = problem
        return
      landmarkFiles = {}
      duplicates = []
      for fileName in sorted(os.listdir(self.transferLandmarkDir.currentPath)):
        for extension in self.TRANSFER_LANDMARK_EXTENSIONS:
          if fileName.lower().endswith(extension):
            base = fileName[:-len(extension)]
            if base in landmarkFiles:
              duplicates.append(base)
            landmarkFiles.setdefault(base, fileName)
      specimens = {}
      unmatched = 0
      otherTemplate = 0
      for fileName in sorted(os.listdir(self.transferModelDir.currentPath)):
        base, extension = os.path.splitext(fileName)
        if extension.lower() not in self.TRANSFER_MODEL_EXTENSIONS:
          continue
        if base in specimens:
          duplicates.append(base)
          continue
        if base not in landmarkFiles:
          unmatched += 1
          continue
        specimen = {"model": os.path.join(self.transferModelDir.currentPath, fileName),
                    "landmarks": os.path.join(self.transferLandmarkDir.currentPath, landmarkFiles[base]),
                    "status": "not processed", "reviewed": False, "notes": ""}
        record = self.readTransferRecord(base)
        if record:
          specimen.update({"status": record.get("status", "error"), "reviewed": bool(record.get("reviewed")), "notes": "; ".join(record.get("warnings", []))})
        elif self.readTransferRecordFile(base) is not None:
          otherTemplate += 1
          specimen["notes"] = "earlier result was made with a different template"
        specimens[base] = specimen
      self.transferSpecimens = specimens
      self.refreshTransferTable()
      remarks = []
      if unmatched:
        remarks.append("%d models have no landmark file with the same name" % unmatched)
      if duplicates:
        remarks.append("more than one file for %s: only the first one is used" % ", ".join(sorted(set(duplicates))))
      if otherTemplate:
        remarks.append("%d earlier results were made with a different template and will be redone" % otherTemplate)
      self.transferStatusLabel.text = "%d specimens found%s." % (len(specimens), (" (" + "; ".join(remarks) + ")") if remarks else "")

    def templateFingerprint(self):
      """Fingerprint of the template's content, stored in each record so records of another template are not reused."""
      import hashlib
      try:
        with open(self.transferTemplatePath.currentPath, "rb") as templateFile:
          return hashlib.sha1(templateFile.read()).hexdigest()
      except OSError:
        return None

    def readTransferRecord(self, name, sameTemplateOnly=True):
      """The saved record of a specimen, or None. A record made with a different template is ignored."""
      record = self.readTransferRecordFile(name)
      if record is not None and sameTemplateOnly and record.get("template_sha1") != self.templateFingerprint():
        return None
      return record

    def readTransferRecordFile(self, name):
      path = self.transferRecordPath(name)
      if not os.path.isfile(path):
        return None
      try:
        with open(path) as recordFile:
          return json.load(recordFile)
      except Exception as e:
        logging.warning(f"PlaceLandmarkGrid: could not read {path}: {e}")
        return None

    def transferVisibleNames(self):
      names = list(self.transferSpecimens.keys())
      if self.transferFlaggedOnlyCheckBox.checked:
        names = [name for name in names if self.transferSpecimens[name]["status"] in ("flagged", "error")]
      return names

    def refreshTransferTable(self, *unused):
      names = self.transferVisibleNames()
      self.transferTable.setRowCount(len(names))
      for row, name in enumerate(names):
        specimen = self.transferSpecimens[name]
        values = [name + ("  (open)" if name == self.transferCurrent else ""), specimen["status"], "yes" if specimen["reviewed"] else "", specimen["notes"]]
        for column, value in enumerate(values):
          item = qt.QTableWidgetItem(value)
          if column == 1:
            item.setForeground(qt.QBrush(qt.QColor(self.TRANSFER_COLORS.get(specimen["status"], "#000000"))))
          item.setToolTip(value)
          self.transferTable.setItem(row, column, item)
        if name == self.transferCurrent:
          self.transferTable.selectRow(row)
      self.transferTable.resizeColumnToContents(0)
      self.transferTable.resizeColumnToContents(1)
      self.transferTable.resizeColumnToContents(2)
      counts = {}
      for specimen in self.transferSpecimens.values():
        counts[specimen["status"]] = counts.get(specimen["status"], 0) + 1
      reviewed = sum(1 for specimen in self.transferSpecimens.values() if specimen["reviewed"])
      if self.transferSpecimens:
        self.transferStatusLabel.text = ", ".join("%d %s" % (counts[status], status) for status in ("ok", "flagged", "error", "not processed") if status in counts) + "; %d reviewed" % reviewed
      self.updateTransferButtons()

    def updateTransferButtons(self):
      hasSpecimens = bool(self.transferSpecimens)
      self.transferOpenButton.enabled = hasSpecimens
      self.transferNextButton.enabled = hasSpecimens
      self.transferNextFlaggedButton.enabled = hasSpecimens
      self.transferRunAllButton.enabled = hasSpecimens
      self.transferSaveButton.enabled = self.transferCurrent is not None

    def selectedTransferName(self):
      row = self.transferTable.currentRow()
      names = self.transferVisibleNames()
      return names[row] if 0 <= row < len(names) else None

    def onTransferOpenSelected(self, *unused):
      name = self.selectedTransferName()
      if name:
        self.openTransferSpecimen(name)

    def onTransferNext(self):
      names = self.transferVisibleNames()
      if not names:
        return
      index = names.index(self.transferCurrent) + 1 if self.transferCurrent in names else 0
      if index >= len(names):
        self.transferStatusLabel.text = "That was the last specimen in the list."
        return
      self.openTransferSpecimen(names[index])

    def onTransferNextFlagged(self):
      names = list(self.transferSpecimens.keys())
      start = names.index(self.transferCurrent) + 1 if self.transferCurrent in names else 0
      for name in names[start:] + names[:start]:
        specimen = self.transferSpecimens[name]
        if specimen["status"] in ("flagged", "error") and not specimen["reviewed"] and name != self.transferCurrent:
          self.openTransferSpecimen(name)
          return
      self.transferStatusLabel.text = "No more specimens need attention."

    def confirmLeaveTransferSpecimen(self):
      """Ask what to do with unsaved changes of the open specimen. False if the user cancels."""
      if self.transferCurrent is None or not self.transferDirty:
        return True
      answer = qt.QMessageBox.question(slicer.util.mainWindow(), "Unsaved changes",
        "%s has changes that are not saved. Save them?" % self.transferCurrent,
        qt.QMessageBox.Save | qt.QMessageBox.Discard | qt.QMessageBox.Cancel)
      if answer == qt.QMessageBox.Cancel:
        return False
      if answer == qt.QMessageBox.Save:
        self.saveTransferSpecimen(reviewed=True)
      return True

    def removeAllPatches(self):
      """Remove every patch and its helper nodes from the scene and reset the patch list."""
      patches = list(self.patchList)
      self.updatingGUI = True
      self.patchList = []
      while self.gridSelector.count > 1:
        self.gridSelector.removeItem(1)
      self.gridSelector.setCurrentIndex(0)
      self.patchCounter = -1
      self.patch = None
      self.removeLandmarkObservers()
      shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
      for patch in patches:
        nodes = [patch.cornerPoint0, patch.cornerPoint1, patch.cornerPoint2, patch.cornerPoint3,
                 patch.midPoint0, patch.midPoint1, patch.midPoint2, patch.midPoint3,
                 patch.gridLine0, patch.gridLine1, patch.gridLine2, patch.gridLine3, getattr(patch, "outlineCurve", None)]
        if patch.hasGrid:
          nodes += [patch.gridNode, patch.gridModel]
        for node in nodes:
          if node is not None and node.GetScene() is not None:
            slicer.mrmlScene.RemoveNode(node)
        patch.removeSurfaceNodes()
        shNode.RemoveItem(patch.folder)
      self.updatingGUI = False
      self.updateMidPointStatus()
      self.patchCheckLabel.text = ""

    def closeTransferSpecimen(self):
      self.removeAllPatches()
      for node in self.transferNodes:
        if node is not None and node.GetScene() is not None:
          slicer.mrmlScene.RemoveNode(node)
      self.transferNodes = []
      self.transferCurrent = None
      self.transferDirty = False
      self.transferOriginalLandmarks = None

    def applyTemplate(self, data, landmarkNode):
      """
      Build the patches of a template on the selected model and the given landmark list.
      Returns a message if it could not be done, otherwise None.
      """
      for key in ("number_of_landmarks", "properties", "patches"):
        if key not in data:
          return "the template file has no '%s' entry" % key
      if landmarkNode.GetNumberOfControlPoints() != data["number_of_landmarks"]:
        return "the template expects %d landmarks, this specimen has %d" % (data["number_of_landmarks"], landmarkNode.GetNumberOfControlPoints())
      properties = data["properties"]
      for slider, key in ((self.projectionDistanceSlider, "projection_factor"), (self.relaxationSlider, "relaxation_factor"), (self.iterationsSlider, "grid_smoothing_iterations")):
        wasBlocked = slider.blockSignals(True)  # set the value without rebuilding a patch
        slider.value = properties[key]
        slider.blockSignals(wasBlocked)
      for patchData in data["patches"]:
        wasBlocked = self.sampleRate.blockSignals(True)
        self.sampleRate.value = patchData.get("grid_resolution", 5)
        self.sampleRate.blockSignals(wasBlocked)
        patchNumber = len(self.patchList)
        self.onCreateGridFromPointsButton()
        self.logic.addLandmarksFromTemplateToGrid(patchData["associated_landmark_indexes"], landmarkNode)
        slicer.app.processEvents()
        if len(self.patchList) != patchNumber + 1:
          return "patch %d of the template could not be built" % (patchNumber + 1)
      return None

    def openTransferSpecimen(self, name, ask=True):
      """
      Show a specimen with its patches. A processed specimen comes back as it was saved: with the landmark
      positions and the edge midpoints stored in its record. Returns (status, notes).
      """
      problem = self.transferPathsProblem()
      if problem:
        self.transferStatusLabel.text = problem
        return None
      if ask and not self.confirmLeaveTransferSpecimen():
        return None
      qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
      slicer.app.pauseRender()   # draw the specimen only once it is framed the way the previous one was
      try:
        viewDirections = self.viewDirections()   # loading data into an empty scene resets the cameras
        self.closeTransferSpecimen()
        specimen = self.transferSpecimens[name]
        with open(self.transferTemplatePath.currentPath) as templateFile:
          template = json.load(templateFile)
        modelNode = slicer.util.loadModel(specimen["model"])
        landmarkNode = slicer.util.loadMarkups(specimen["landmarks"])
        self.transferNodes = [modelNode, landmarkNode]
        self.transferCurrent = name
        self.transferOriginalLandmarks = slicer.util.arrayFromMarkupsControlPoints(landmarkNode).copy()
        record = self.readTransferRecord(name)
        if record and len(record.get("landmarks", [])) == landmarkNode.GetNumberOfControlPoints():
          wasModifying = landmarkNode.StartModify()
          for i, position in enumerate(record["landmarks"]):
            landmarkNode.SetNthControlPointPosition(i, position)
          landmarkNode.EndModify(wasModifying)
        landmarkNode.SetLocked(False)
        for i in range(landmarkNode.GetNumberOfControlPoints()):
          landmarkNode.SetNthControlPointLocked(i, False)
        self.modelSelector.setCurrentNode(modelNode)
        self.fiducialSelector.setCurrentNode(landmarkNode)
        notes = []
        status = "ok"
        polyData = modelNode.GetPolyData()
        if polyData is None or polyData.GetNumberOfCells() == 0:
          error = "the model file has no surface"
        else:
          error = self.applyTemplate(template, landmarkNode)
        if error:
          status = "error"
          notes = [error]
        else:
          if record and record.get("midpoints"):
            moved = []
            for entry in record["midpoints"]:
              if entry["patch"] < len(self.patchList):
                patch = self.patchList[entry["patch"]]
                (patch.midPoint0, patch.midPoint1, patch.midPoint2, patch.midPoint3)[entry["edge"]].SetNthControlPointPosition(0, entry["position"])
                patch.midPointEdited[entry["edge"]] = True
                if patch not in moved:
                  moved.append(patch)
            self.rebuildPatches(moved)
            self.updateMidPointStatus()
          notes = self.updatePatchChecks()
          if notes:
            status = "flagged"
        self.transferDirty = False
        if specimen["status"] == "not processed":
          specimen["notes"] = "; ".join(notes) + (" " if notes else "") + "(not saved yet)"
        slicer.app.processEvents()
        self.frameModelInViews(modelNode, viewDirections)
      except Exception as e:
        import traceback
        logging.error(f"PlaceLandmarkGrid: could not open {name}: {traceback.format_exc()}")
        status = "error"
        notes = ["could not open: %s" % e]
        if self.transferCurrent is None:
          # nothing to save: record the failure so it shows in the table, the report and "Next needing attention"
          self.writeTransferRecord(name, {"status": "error", "reviewed": False, "warnings": notes})
          self.transferSpecimens[name].update({"status": "error", "reviewed": False, "notes": "; ".join(notes)})
          self.writeTransferReport()
      finally:
        slicer.app.resumeRender()
        qt.QApplication.restoreOverrideCursor()
      self.transferOpenStatus = (status, notes)
      self.refreshTransferTable()
      self.transferStatusLabel.text = "{}: {}".format(name, "; ".join(notes) if notes else "no problems found")
      return status, notes

    def viewDirections(self):
      """For each 3D view: the direction the camera looks from and which way is up."""
      directions = []
      layoutManager = slicer.app.layoutManager()
      for viewIndex in range(layoutManager.threeDViewCount):
        cameraNode = slicer.modules.cameras.logic().GetViewActiveCameraNode(layoutManager.threeDWidget(viewIndex).mrmlViewNode())
        if cameraNode is None:
          directions.append(None)
          continue
        camera = cameraNode.GetCamera()
        directions.append((np.array(camera.GetPosition()) - np.array(camera.GetFocalPoint()), np.array(camera.GetViewUp())))
      return directions

    def frameModelInViews(self, modelNode, viewDirections=None):
      """
      Centre the model in every 3D view and zoom to it. The direction the user was looking from (and which
      way was up) is kept, so once a specimen has been turned to a useful side, the next ones open the same way.
      """
      bounds = [0.0] * 6
      modelNode.GetRASBounds(bounds)
      center = np.array([(bounds[0] + bounds[1]) / 2, (bounds[2] + bounds[3]) / 2, (bounds[4] + bounds[5]) / 2])
      size = max(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4])
      if size <= 0:
        return
      layoutManager = slicer.app.layoutManager()
      for viewIndex in range(layoutManager.threeDViewCount):
        viewNode = layoutManager.threeDWidget(viewIndex).mrmlViewNode()
        cameraNode = slicer.modules.cameras.logic().GetViewActiveCameraNode(viewNode)
        if cameraNode is None:
          continue
        camera = cameraNode.GetCamera()
        saved = viewDirections[viewIndex] if viewDirections and viewIndex < len(viewDirections) else None
        if saved is not None:
          direction, viewUp = saved
          camera.SetViewUp(*viewUp)
        else:
          direction = np.array(camera.GetPosition()) - np.array(camera.GetFocalPoint())
        length = np.linalg.norm(direction)
        direction = direction / length if length > 0 else np.array([0.0, 0.0, 1.0])
        wasModifying = cameraNode.StartModify()
        camera.SetFocalPoint(*center)
        camera.SetPosition(*(center + direction * size * 3.0))
        camera.SetParallelScale(size * 0.6)
        viewNode.SetFieldOfView(size * 0.6)
        cameraNode.ResetClippingRange()
        cameraNode.EndModify(wasModifying)

    def onTransferSave(self):
      self.saveTransferSpecimen(reviewed=True)

    def saveTransferSpecimen(self, reviewed):
      """Write the merged landmarks and the record of the open specimen, and update the report."""
      name = self.transferCurrent
      if name is None:
        return False
      landmarkNode = self.transferNodes[1]
      for folder in ("merged_landmarks", "records"):
        os.makedirs(os.path.join(self.transferOutputDir.currentPath, folder), exist_ok=True)
      status, notes = "ok", []
      fixedNumber = semiNumber = 0
      try:
        if self.transferOpenStatus[0] == "error":
          raise ValueError("; ".join(self.transferOpenStatus[1]))
        notes = self.updatePatchChecks()
        if notes:
          status = "flagged"
        logic = PlaceLandmarkGridLogic()
        if any(getattr(patch, "landmarkNode", None) is None for patch in self.patchList) or not self.patchList:
          raise ValueError("a patch is not tied to the landmarks")
        mergedNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", name)
        try:
          logic.mergeLinkedPatches(self.patchList, landmarkNode, mergedNode)
          fixedNumber = landmarkNode.GetNumberOfControlPoints()
          semiNumber = mergedNode.GetNumberOfControlPoints() - fixedNumber
          if not slicer.util.saveNode(mergedNode, self.transferMergedPath(name)):
            raise ValueError("could not write %s" % self.transferMergedPath(name))
        finally:
          slicer.mrmlScene.RemoveNode(mergedNode)
      except Exception as e:
        status, notes = "error", [str(e)]
      landmarks = slicer.util.arrayFromMarkupsControlPoints(landmarkNode)
      movedLandmarks = [int(i) for i in np.where(np.linalg.norm(landmarks - self.transferOriginalLandmarks, axis=1) > 1e-6)[0]]
      midpoints = []
      for patchIndex, patch in enumerate(self.patchList):
        for edge, midNode in enumerate((patch.midPoint0, patch.midPoint1, patch.midPoint2, patch.midPoint3)):
          if patch.midPointEdited[edge]:
            midpoints.append({"patch": patchIndex, "edge": edge, "position": list(midNode.GetNthControlPointPosition(0))})
      # 2. a specimen that could not be processed is never marked reviewed, so it keeps coming up for attention
      reviewed = bool(reviewed) and status != "error"
      self.writeTransferRecord(name, {"status": status, "reviewed": reviewed, "warnings": notes,
                "fixed_landmarks": fixedNumber, "semi_landmarks": semiNumber,
                "moved_landmark_indexes": movedLandmarks, "landmarks": landmarks.tolist(), "midpoints": midpoints})
      self.transferSpecimens[name].update({"status": status, "reviewed": reviewed, "notes": "; ".join(notes)})
      self.transferDirty = False
      self.writeTransferReport()
      self.refreshTransferTable()
      self.transferStatusLabel.text = f"{name} saved ({status})."
      return status != "error"

    def writeTransferRecord(self, name, fields):
      os.makedirs(os.path.dirname(self.transferRecordPath(name)), exist_ok=True)
      record = {"specimen": name, "template": os.path.basename(self.transferTemplatePath.currentPath),
                "template_sha1": self.templateFingerprint(), "saved": time.strftime("%Y-%m-%d %H:%M:%S")}
      record.update(fields)
      with open(self.transferRecordPath(name), "w") as recordFile:
        json.dump(record, recordFile, indent=1)

    def writeTransferReport(self):
      """One line per specimen in transfer_report.csv in the output folder."""
      import csv
      with open(os.path.join(self.transferOutputDir.currentPath, "transfer_report.csv"), "w", newline="") as reportFile:
        writer = csv.writer(reportFile)
        writer.writerow(["specimen", "status", "reviewed", "fixed_landmarks", "semi_landmarks", "moved_landmarks", "edited_midpoints", "notes", "saved"])
        for name in self.transferSpecimens:
          record = self.readTransferRecord(name)
          if record is None:
            writer.writerow([name, "not processed", "", "", "", "", "", "", ""])
          else:
            writer.writerow([name, record.get("status", ""), "yes" if record.get("reviewed") else "no", record.get("fixed_landmarks", ""), record.get("semi_landmarks", ""),
                             len(record.get("moved_landmark_indexes", [])), len(record.get("midpoints", [])), "; ".join(record.get("warnings", [])), record.get("saved", "")])

    def onTransferStop(self):
      self.transferStopRequested = True

    def onTransferRunAll(self):
      """Apply the template to every specimen without a result and save it, without stopping for review."""
      if not self.confirmLeaveTransferSpecimen():
        return
      names = [name for name, specimen in self.transferSpecimens.items() if specimen["status"] == "not processed"]
      self.transferStopRequested = False
      self.transferStopButton.enabled = True
      self.transferRunAllButton.enabled = False
      done = 0
      try:
        for name in names:
          if self.transferStopRequested:
            break
          self.openTransferSpecimen(name, ask=False)
          if self.transferCurrent == name:
            self.saveTransferSpecimen(reviewed=False)
          done += 1
          self.transferStatusLabel.text = "Processed %d of %d (%s)." % (done, len(names), name)
          slicer.app.processEvents()
        self.closeTransferSpecimen()
      finally:
        self.transferStopButton.enabled = False
        self.refreshTransferTable()
      flagged = sum(1 for specimen in self.transferSpecimens.values() if specimen["status"] in ("flagged", "error") and not specimen["reviewed"])
      self.transferStatusLabel.text = "Processed %d of %d specimens%s. %d need attention." % (done, len(names), " (stopped)" if self.transferStopRequested else "", flagged)

    def updateCurrentPatch(self, newPatch):
      if self.patch is not None:
        self.patch.setLockPatch(True)
      self.patch = newPatch
      self.patch.setLockPatch(False)
      self.sampleRate.value = self.patch.resolution

    def onSceneClose(self, caller, event):
      """
      Called when the scene is about to be closed. Clean up all patches and reset state.
      """
      # Prevent GUI updates from triggering during cleanup
      self.updatingGUI = True

      # Clean up observers from all patches before clearing
      for patch in self.patchList:
        try:
          if hasattr(patch, 'tagC0') and patch.cornerPoint0:
            patch.cornerPoint0.RemoveObserver(patch.tagC0)
          if hasattr(patch, 'tagC1') and patch.cornerPoint1:
            patch.cornerPoint1.RemoveObserver(patch.tagC1)
          if hasattr(patch, 'tagC2') and patch.cornerPoint2:
            patch.cornerPoint2.RemoveObserver(patch.tagC2)
          if hasattr(patch, 'tagC3') and patch.cornerPoint3:
            patch.cornerPoint3.RemoveObserver(patch.tagC3)
          if hasattr(patch, 'tag_M0') and patch.midPoint0:
            patch.midPoint0.RemoveObserver(patch.tag_M0)
          if hasattr(patch, 'tag_M1') and patch.midPoint1:
            patch.midPoint1.RemoveObserver(patch.tag_M1)
          if hasattr(patch, 'tag_M2') and patch.midPoint2:
            patch.midPoint2.RemoveObserver(patch.tag_M2)
          if hasattr(patch, 'tag_M3') and patch.midPoint3:
            patch.midPoint3.RemoveObserver(patch.tag_M3)
        except:
          pass  # Node may already be deleted

      # Clear the patch list
      self.patchList = []
      self.removeLandmarkObservers()
      self.updateMidPointStatus()
      self.patchCheckLabel.text = ""
      _meshCache.clear()
      self.transferCurrent = None
      self.transferNodes = []
      self.transferDirty = False
      self.refreshTransferTable()

      # Reset counter
      self.patchCounter = -1

      # Clear current patch reference
      if hasattr(self, 'patch'):
        self.patch = None

      # Clear logic's active outline
      if self.logic:
        self.logic.activeOutline = None

      # Clear the dropdown (keep only "None")
      while self.gridSelector.count > 1:
        self.gridSelector.removeItem(1)

      # Reset to "None"
      self.gridSelector.setCurrentIndex(0)

      # Re-enable GUI updates
      self.updatingGUI = False

    @vtk.calldata_type(vtk.VTK_INT)
    def deleteObservers(self, caller, event, removedItem):
      shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
      removedNode = shNode.GetItemDataNode(removedItem) if removedItem else None
      if removedNode is not None and removedNode.IsA('vtkMRMLNode'):
        removedNode.RemoveAllObservers()
        removedNodeGridName = shNode.GetItemName(removedItem)
        removedNodeName = removedNodeGridName.replace("grid", "gridPatch")
        allGrids = [self.gridSelector.itemText(i) for i in range(self.gridSelector.count)]
        if removedNodeName in allGrids:
          index = allGrids.index(removedNodeName)
          self.gridSelector.removeItem(index)
          removedPatch = self.patchList.pop(index-1)
          removedPatch.removeSurfaceNodes()
          self.updateMidPointStatus()
          self.updatePatchChecks()

    def onMergeAllPatches(self):
      """
      Merge every patch with the selected point list into one new point list, and say how it was done.
      """
      patches = [patch for patch in self.patchList if patch.hasGrid]
      if not patches:
        return
      landmarkNode = self.fiducialSelector.currentNode()
      logic = PlaceLandmarkGridLogic()
      gridNodeList = vtk.vtkCollection()
      for patch in patches:
        gridNodeList.AddItem(patch.gridNode)
      markupNodeList = vtk.vtkCollection()
      if landmarkNode:
        markupNodeList.AddItem(landmarkNode)
      mergedNode = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode', "mergedGridMarkupsNode")
      mergedNode.GetDisplayNode().SetSelectedColor([1, 0, 1])
      mergedNode.GetDisplayNode().SetTextScale(0)
      linkedPatches = logic.linkedPatchesForMerge(gridNodeList, markupNodeList, self.patchList)
      try:
        if linkedPatches:
          logic.mergeLinkedPatches(linkedPatches, landmarkNode, mergedNode)
          how = "each shared point kept once, no tolerance used"
        else:
          tolerance = self.mergeToleranceSlider.value
          logic.mergePointsAndGrids(gridNodeList, markupNodeList, mergedNode, tolerance)
          how = "by distance with tolerance %.2f, because not every patch sits on landmarks of the selected point list" % tolerance
      except ValueError as e:
        slicer.mrmlScene.RemoveNode(mergedNode)
        self.mergeAllStatusLabel.text = "Not merged: %s" % e
        return None
      mergedNode.SetLocked(True)
      descriptions = [mergedNode.GetNthControlPointDescription(i) for i in range(mergedNode.GetNumberOfControlPoints())]
      self.mergeAllStatusLabel.text = "%s: %d points (%d semi-landmarks, %d landmarks); %s." % (mergedNode.GetName(), len(descriptions), descriptions.count("Semi"), descriptions.count("Fixed"), how)
      return mergedNode

    def onMergeGridButton(self):
      logic =  PlaceLandmarkGridLogic()
      toleranceValue = self.mergeToleranceSlider.value
      logic.mergeGrids(self.gridView, self.markupsGridView, toleranceValue, self.patchList)

    def updateMergeGridButton(self):
      gridNodes=self.gridView.selectedIndexes()
      markupsGridNodes = self.markupsGridView.selectedIndexes()
      self.mergeGridButton.enabled = bool(gridNodes or markupsGridNodes)

#
# InteractivePatch class definition
#
class InteractivePatch:
  midPointsEditable = False  # one switch for all patches, set from the module panel
  def __init__(self, closedCurve, surfaceConstraintNode, gridID):
    self.name = "gridPatch_" + gridID
    self.gridID = gridID
    self.fullModel = surfaceConstraintNode
    if SIDE_AWARE_SURFACE:
      outline = [closedCurve.GetNthControlPointPosition(i) for i in range(4)]
      surfaceConstraintNode = makeFacingSubmesh(self.fullModel, outline, "patchSurface_" + gridID)
      # each edge gets a surface that depends only on its own two corners, so neighbouring patches agree on it
      self.edgeConstraintNodes = [makeFacingSubmesh(self.fullModel, [outline[k], outline[(k+1) % 4]], "edgeSurface_%s_%d" % (gridID, k)) for k in range(4)]
    else:
      self.edgeConstraintNodes = [surfaceConstraintNode] * 4
    self.constraintNode = surfaceConstraintNode
    self.hasGrid = False
    self.resolution = 5
    self.midPointEdited = [False, False, False, False]  # per edge: moved by hand since it was last centered
    self.colorValue=[0,0,0]
    colorNode=slicer.util.getNode("vtkMRMLColorTableNodeLabels")
    colorNode.GetLookupTable().GetColor(int(gridID)+1,self.colorValue)

    self.cornerPoint0 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint0")
    self.cornerPoint0.AddControlPoint(closedCurve.GetNthControlPointPosition(0))
    self.cornerPoint0.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint0.GetDisplayNode().SetTextScale(0)
    self.cornerPoint0.GetDisplayNode().SetOpacity(0.3)
    self.tagC0 = self.cornerPoint0.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)
    self.cornerPoint1 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint1")
    self.cornerPoint1.AddControlPoint(closedCurve.GetNthControlPointPosition(1))
    self.cornerPoint1.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint1.GetDisplayNode().SetTextScale(0)
    self.cornerPoint1.GetDisplayNode().SetOpacity(0.3)
    self.tagC1 = self.cornerPoint1.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)
    self.cornerPoint2 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint2")
    self.cornerPoint2.AddControlPoint(closedCurve.GetNthControlPointPosition(2))
    self.cornerPoint2.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint2.GetDisplayNode().SetTextScale(0)
    self.cornerPoint2.GetDisplayNode().SetOpacity(0.3)
    self.tagC2 = self.cornerPoint2.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)
    self.cornerPoint3 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint3")
    self.cornerPoint3.AddControlPoint(closedCurve.GetNthControlPointPosition(3))
    self.cornerPoint3.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint3.GetDisplayNode().SetTextScale(0)
    self.cornerPoint3.GetDisplayNode().SetOpacity(0.3)
    self.tagC3 = self.cornerPoint3.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)

    self.gridLine0 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine0")
    self.gridLine0.AddControlPoint(closedCurve.GetNthControlPointPosition(0))
    self.gridLine0.AddControlPoint(closedCurve.GetNthControlPointPosition(1))
    self.gridLine0.SetAndObserveSurfaceConstraintNode(self.edgeConstraintNodes[0])
    self.gridLine0.ResampleCurveWorld(self.gridLine0.GetCurveLengthWorld()/2)
    self.gridLine0.SetFixedNumberOfControlPoints(True)
    self.gridLine0.GetDisplayNode().SetGlyphScale(2.5)
    self.gridLine0.GetDisplayNode().SetTextScale(0)
    self.gridLine0.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.gridLine0.LockedOn()

    self.gridLine1 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine1")
    self.gridLine1.AddControlPoint(closedCurve.GetNthControlPointPosition(1))
    self.gridLine1.AddControlPoint(closedCurve.GetNthControlPointPosition(2))
    self.gridLine1.SetAndObserveSurfaceConstraintNode(self.edgeConstraintNodes[1])
    self.gridLine1.ResampleCurveWorld(self.gridLine1.GetCurveLengthWorld()/2)
    self.gridLine1.SetFixedNumberOfControlPoints(True)
    self.gridLine1.GetDisplayNode().SetGlyphScale(2.5)
    self.gridLine1.GetDisplayNode().SetTextScale(0)
    self.gridLine1.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.gridLine1.LockedOn()

    self.gridLine2 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine2")
    self.gridLine2.AddControlPoint(closedCurve.GetNthControlPointPosition(2))
    self.gridLine2.AddControlPoint(closedCurve.GetNthControlPointPosition(3))
    self.gridLine2.SetAndObserveSurfaceConstraintNode(self.edgeConstraintNodes[2])
    self.gridLine2.ResampleCurveWorld(self.gridLine2.GetCurveLengthWorld()/2)
    self.gridLine2.SetFixedNumberOfControlPoints(True)
    self.gridLine2.GetDisplayNode().SetGlyphScale(2.5)
    self.gridLine2.GetDisplayNode().SetTextScale(0)
    self.gridLine2.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.gridLine2.LockedOn()

    self.gridLine3 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine3")
    self.gridLine3.AddControlPoint(closedCurve.GetNthControlPointPosition(3))
    self.gridLine3.AddControlPoint(closedCurve.GetNthControlPointPosition(0))
    self.gridLine3.SetAndObserveSurfaceConstraintNode(self.edgeConstraintNodes[3])
    self.gridLine3.ResampleCurveWorld(self.gridLine3.GetCurveLengthWorld()/2)
    self.gridLine3.SetFixedNumberOfControlPoints(True)
    self.gridLine3.GetDisplayNode().SetGlyphScale(2.5)
    self.gridLine3.GetDisplayNode().SetTextScale(0)
    self.gridLine3.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.gridLine3.LockedOn()

    self.midPoint0 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "midPoint0")
    self.midPoint0.AddControlPoint(self.gridLine0.GetNthControlPointPosition(1))
    self.midPoint0.GetDisplayNode().SetSelectedColor(0,0,1)
    self.midPoint0.GetDisplayNode().SetTextScale(0)
    self.midPoint0.GetDisplayNode().SetGlyphScale(3.2)
    self.tag_M0 = self.midPoint0.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateMidPoint)
    self.midPoint1 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "midPoint1")
    self.midPoint1.AddControlPoint(self.gridLine1.GetNthControlPointPosition(1))
    self.midPoint1.GetDisplayNode().SetSelectedColor(0,0,1)
    self.midPoint1.GetDisplayNode().SetTextScale(0)
    self.midPoint1.GetDisplayNode().SetGlyphScale(3.2)
    self.tag_M1 = self.midPoint1.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateMidPoint)
    self.midPoint2 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "midPoint2")
    self.midPoint2.AddControlPoint(self.gridLine2.GetNthControlPointPosition(1))
    self.midPoint2.GetDisplayNode().SetSelectedColor(0,0,1)
    self.midPoint2.GetDisplayNode().SetTextScale(0)
    self.midPoint2.GetDisplayNode().SetGlyphScale(3.2)
    self.tag_M2 = self.midPoint2.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateMidPoint)
    self.midPoint3 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "midPoint3")
    self.midPoint3.AddControlPoint(self.gridLine3.GetNthControlPointPosition(1))
    self.midPoint3.GetDisplayNode().SetSelectedColor(0,0,1)
    self.midPoint3.GetDisplayNode().SetTextScale(0)
    self.midPoint3.GetDisplayNode().SetGlyphScale(3.2)
    self.tag_M3 = self.midPoint3.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateMidPoint)

    shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
    sceneItemID = shNode.GetSceneItemID()
    self.folder = shNode.CreateFolderItem(sceneItemID, self.name)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.cornerPoint0), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.cornerPoint1), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.cornerPoint2), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.cornerPoint3), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.midPoint0), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.midPoint1), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.midPoint2), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.midPoint3), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.gridLine0), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.gridLine1), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.gridLine2), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.gridLine3), self.folder)

    self.updatingNodesActive = False

  def rebuildSurface(self, corners):
    if self.constraintNode is self.fullModel:
      return
    oldNodes = [self.constraintNode] + list(self.edgeConstraintNodes)
    self.constraintNode = makeFacingSubmesh(self.fullModel, corners, oldNodes[0].GetName())
    self.edgeConstraintNodes = [makeFacingSubmesh(self.fullModel, [corners[k], corners[(k+1) % 4]], oldNodes[k+1].GetName()) for k in range(4)]
    for k, gridLine in enumerate((self.gridLine0, self.gridLine1, self.gridLine2, self.gridLine3)):
      gridLine.SetAndObserveSurfaceConstraintNode(self.edgeConstraintNodes[k])
    for oldNode in oldNodes:
      slicer.mrmlScene.RemoveNode(oldNode)

  def updateLandmarkIndexes(self):
    """
    Landmarks are followed by their ID, so the tie survives adding or deleting other landmarks in the list.
    Returns False if the patch is not tied to landmarks or one of its landmarks no longer exists.
    """
    if getattr(self, "landmarkNode", None) is None or self.landmarkNode.GetScene() is None:
      return False
    indexes = [self.landmarkNode.GetNthControlPointIndexByID(landmarkID) for landmarkID in self.landmarkIDs]
    if min(indexes) < 0:
      return False
    self.landmarkIndexes = indexes
    return True

  def removeSurfaceNodes(self):
    """Remove the hidden working surfaces of this patch from the scene."""
    if self.constraintNode is self.fullModel:
      return
    for node in [self.constraintNode] + list(self.edgeConstraintNodes):
      if node is not None and node.GetScene() is not None:
        slicer.mrmlScene.RemoveNode(node)

  def initializeGrid(self, gridResolution):
    # set up grid and supporting nodes
    if not self.hasGrid:
      self.gridNode=slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsGridSurfaceNode",f"grid_{self.gridID}")
      self.gridModel=slicer.mrmlScene.AddNewNodeByClass("vtkMRMLModelNode",f"gridModel_{self.gridID}")
    self.gridNode.SetOutputSurfaceModelNodeID(self.gridModel.GetID())
    self.gridNode.SetGridResolution(gridResolution,gridResolution)
    self.gridNode.RemoveAllControlPoints()
    self.hasGrid = True
    # update view
    self.gridModel.SetDisplayVisibility(False)
    self.gridModel.HideFromEditorsOn()
    self.gridNode.GetDisplayNode().SetGlyphScale(2.5)
    self.gridNode.LockedOn()
    self.gridNode.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.resolution = gridResolution

    shNode = slicer.mrmlScene.GetSubjectHierarchyNode()
    shNode.SetItemParent(shNode.GetItemByDataNode(self.gridModel), self.folder)
    shNode.SetItemParent(shNode.GetItemByDataNode(self.gridNode), self.folder)

  def unsetGridLine(self, gridLine):
    gridLine.LockedOff()
    gridLine.SetFixedNumberOfControlPoints(False)
    gridLine.RemoveNthControlPoint(1)

  def resetGridLine(self, gridLine):
    gridLine.ResampleCurveWorld(gridLine.GetCurveLengthWorld()/2)
    gridLine.SetFixedNumberOfControlPoints(True)
    gridLine.LockedOn()

  def updateCornerPoint(self, caller, eventId):
    if not self.updatingNodesActive:
      self.updatingNodesActive = True
      if caller.GetName() == "cornerPoint0":
        self.unsetGridLine(self.gridLine0)
        self.unsetGridLine(self.gridLine3)
        self.gridLine0.SetNthControlPointPosition(0, caller.GetNthControlPointPosition(0))
        self.gridLine3.SetNthControlPointPosition(1, caller.GetNthControlPointPosition(0))
        self.resetGridLine(self.gridLine0)
        self.resetGridLine(self.gridLine3)
        self.midPoint0.SetNthControlPointPosition(0,self.gridLine0.GetNthControlPointPosition(1))
        self.midPoint3.SetNthControlPointPosition(0,self.gridLine3.GetNthControlPointPosition(1))
      elif caller.GetName() == "cornerPoint1":
        self.unsetGridLine(self.gridLine0)
        self.unsetGridLine(self.gridLine1)
        self.gridLine0.SetNthControlPointPosition(1, caller.GetNthControlPointPosition(0))
        self.gridLine1.SetNthControlPointPosition(0, caller.GetNthControlPointPosition(0))
        self.resetGridLine(self.gridLine0)
        self.resetGridLine(self.gridLine1)
        self.midPoint0.SetNthControlPointPosition(0,self.gridLine0.GetNthControlPointPosition(1))
        self.midPoint1.SetNthControlPointPosition(0,self.gridLine1.GetNthControlPointPosition(1))
      elif caller.GetName() == "cornerPoint2":
        self.unsetGridLine(self.gridLine1)
        self.unsetGridLine(self.gridLine2)
        self.gridLine1.SetNthControlPointPosition(1, caller.GetNthControlPointPosition(0))
        self.gridLine2.SetNthControlPointPosition(0, caller.GetNthControlPointPosition(0))
        self.resetGridLine(self.gridLine1)
        self.resetGridLine(self.gridLine2)
        self.midPoint1.SetNthControlPointPosition(0,self.gridLine1.GetNthControlPointPosition(1))
        self.midPoint2.SetNthControlPointPosition(0,self.gridLine2.GetNthControlPointPosition(1))
      elif caller.GetName() == "cornerPoint3":
        self.unsetGridLine(self.gridLine2)
        self.unsetGridLine(self.gridLine3)
        self.gridLine2.SetNthControlPointPosition(1, caller.GetNthControlPointPosition(0))
        self.gridLine3.SetNthControlPointPosition(0, caller.GetNthControlPointPosition(0))
        self.resetGridLine(self.gridLine2)
        self.resetGridLine(self.gridLine3)
        self.midPoint2.SetNthControlPointPosition(0,self.gridLine2.GetNthControlPointPosition(1))
        self.midPoint3.SetNthControlPointPosition(0,self.gridLine3.GetNthControlPointPosition(1))
      # moving a corner re-centers the midpoints of the two edges that end on it
      corner = {"cornerPoint0": 0, "cornerPoint1": 1, "cornerPoint2": 2, "cornerPoint3": 3}.get(caller.GetName())
      if corner is not None:
        self.midPointEdited[corner] = False
        self.midPointEdited[(corner - 1) % 4] = False
      self.updatingNodesActive = False

  def updateMidPoint(self, caller, eventId):
    if not self.updatingNodesActive:
      self.updatingNodesActive = True
      self.gridLine0.SetNthControlPointPosition(1,self.midPoint0.GetNthControlPointPosition(0))
      self.gridLine1.SetNthControlPointPosition(1,self.midPoint1.GetNthControlPointPosition(0))
      self.gridLine2.SetNthControlPointPosition(1,self.midPoint2.GetNthControlPointPosition(0))
      self.gridLine3.SetNthControlPointPosition(1,self.midPoint3.GetNthControlPointPosition(0))
      self.updatingNodesActive = False

  def setLockPatch(self, setLocked):
    # Corners of a patch tied to landmarks never move on their own: the landmark is moved instead.
    # Edge midpoints stay movable on every patch, selected or not.
    cornersLocked = True if getattr(self, "landmarkIndexes", None) else setLocked
    for cornerNode in (self.cornerPoint0, self.cornerPoint1, self.cornerPoint2, self.cornerPoint3):
      cornerNode.SetLocked(cornersLocked)
    for midNode in (self.midPoint0, self.midPoint1, self.midPoint2, self.midPoint3):
      midNode.SetLocked(not InteractivePatch.midPointsEditable)

  def resetMidPoints(self):
    """Put all four edge midpoints back to the middle of their edges."""
    self.updatingNodesActive = True
    for gridLine, midNode in ((self.gridLine0, self.midPoint0), (self.gridLine1, self.midPoint1), (self.gridLine2, self.midPoint2), (self.gridLine3, self.midPoint3)):
      self.unsetGridLine(gridLine)
      self.resetGridLine(gridLine)
      midNode.SetNthControlPointPosition(0, gridLine.GetNthControlPointPosition(1))
    self.midPointEdited = [False, False, False, False]
    self.updatingNodesActive = False


#
# Surface helpers
#
# A patch is built on the faces of the model that face the same way as the surface at its corner landmarks.
# Faces on the inside of the bone, or on the walls of a suture, face another way and are left out, so edge curves
# and projected points cannot land on them.
SIDE_AWARE_SURFACE = True

_meshCache = {}

def meshArrays(modelNode):
    """points, triangles, face centers, unit face normals (outward), locator, diagonal. Cached per model."""
    pd = modelNode.GetPolyData()
    key = (modelNode.GetID(), pd.GetMTime())
    if _meshCache.get("key") != key:
        tri = vtk.vtkTriangleFilter(); tri.SetInputData(pd); tri.PassLinesOff(); tri.PassVertsOff(); tri.Update()
        tpd = tri.GetOutput()
        P = numpy_support.vtk_to_numpy(tpd.GetPoints().GetData()).astype(float)
        T = numpy_support.vtk_to_numpy(tpd.GetPolys().GetConnectivityArray()).reshape(-1, 3).astype(np.int64)
        C = P[T].mean(axis=1)
        N = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
        A = np.linalg.norm(N, axis=1); N = N / np.maximum(A, 1e-12)[:, None]
        loc = vtk.vtkStaticCellLocator(); loc.SetDataSet(tpd); loc.BuildLocator()
        diag = tpd.GetLength()
        m = dict(P=P, T=T, C=C, N=N, A=A / 2, loc=loc, pd=tpd, diag=diag)
        # make sure normals point out of the bone: test a sample of faces, a normal pointing out of the
        # solid should see less material on its side. Use rays: outward rays escape more often than inward ones.
        rng = np.random.default_rng(0); idx = rng.choice(len(T), size=min(400, len(T)), replace=False)
        out = sum(not _blocked(m, C[i], N[i]) for i in idx); inn = sum(not _blocked(m, C[i], -N[i]) for i in idx)
        m["flipped"] = bool(inn > out)
        if m["flipped"]: m["N"] = -N
        pl = vtk.vtkStaticPointLocator(); pl.SetDataSet(tpd); pl.BuildLocator(); m["ploc"] = pl
        _meshCache.clear(); _meshCache.update(m); _meshCache["key"] = key
    return _meshCache

def _blocked(m, c, n):
    """True if a ray leaving point c in direction n hits the mesh again."""
    p1 = c + n * (1e-4 * m["diag"]); p2 = c + n * m["diag"]
    t = vtk.reference(0.0); x = [0.0] * 3; pc = [0.0] * 3; sub = vtk.reference(0)
    return bool(m["loc"].IntersectWithLine(p1.tolist(), p2.tolist(), 1e-6, t, x, pc, sub))

def cornerReferenceNormal(m, corner):
    """Outward direction of the surface at a landmark, from nearby faces that can be seen from outside.
    Depends only on the landmark position and the model, never on the patch."""
    c = np.asarray(corner, float)
    key = tuple(np.round(c, 6))
    cache = m.setdefault("cornerN", {})
    if key not in cache:
        radius = 0.04 * m["diag"]
        d = np.linalg.norm(m["C"] - c, axis=1)
        near = np.where(d < radius)[0]
        near = near[np.argsort(d[near], kind="stable")]
        if len(near) > 250:
            near = near[np.linspace(0, len(near) - 1, 250).astype(int)]
        vis = [i for i in near if not _blocked(m, m["C"][i], m["N"][i])]
        use = vis if len(vis) >= 5 else list(near)
        n = (m["N"][use] * m["A"][use][:, None]).sum(axis=0) if len(use) else np.zeros(3)
        cache[key] = n / max(np.linalg.norm(n), 1e-12)
    return cache[key]

def referenceNormalsAt(points, anchors, anchorNormals):
    d2 = ((points[:, None, :] - np.asarray(anchors)[None]) ** 2).sum(axis=2)
    w = 1.0 / (d2 + 1e-9)
    n = (w[:, :, None] * anchorNormals[None]).sum(axis=1)
    return n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]

def makeFacingSubmesh(modelNode, anchors, name="patchSurface", minAgreement=0.2):
    """Hidden model with only the faces near the anchor landmarks that face the same way as the surface at
    those landmarks (fix A). anchors: the 4 corners of a patch, or the 2 ends of an edge. The result depends
    only on the set of anchors and the model, so an edge gets the same surface in every patch that uses it."""
    m = meshArrays(modelNode)
    anchors = np.asarray(anchors, float)
    anchors = anchors[np.lexsort(anchors.T[::-1])]   # same order whichever way the edge or patch was given
    refN = np.array([cornerReferenceNormal(m, c) for c in anchors])
    lo = anchors.min(axis=0); hi = anchors.max(axis=0); pad = 0.5 * np.linalg.norm(hi - lo)
    box = np.all((m["C"] > lo - pad) & (m["C"] < hi + pad), axis=1)
    idx = np.where(box)[0]
    ref = referenceNormalsAt(m["C"][idx], anchors, refN)
    keep = idx[(m["N"][idx] * ref).sum(axis=1) > minAgreement]
    if len(keep) == 0:
        # nothing faces the expected way here: use every nearby face, or the whole model, so there is a surface to work on
        keep = idx if len(idx) else np.arange(len(m["T"]))
    T = m["T"][keep]
    used, inv = np.unique(T, return_inverse=True)
    pts = vtk.vtkPoints(); pts.SetData(numpy_support.numpy_to_vtk(m["P"][used], deep=True))
    cells = vtk.vtkCellArray()
    conn = inv.reshape(-1, 3).astype(np.int64)
    cells.SetData(3, numpy_support.numpy_to_vtkIdTypeArray(conn.ravel(), deep=True))
    pd = vtk.vtkPolyData(); pd.SetPoints(pts); pd.SetPolys(cells)
    fn = m["N"][keep] * m["A"][keep][:, None]
    vn = np.zeros((len(used), 3))
    for k in range(3): np.add.at(vn, conn[:, k], fn)
    vn /= np.maximum(np.linalg.norm(vn, axis=1), 1e-12)[:, None]
    arr = numpy_support.numpy_to_vtk(vn.astype(np.float32), deep=True); arr.SetName("Normals"); pd.GetPointData().SetNormals(arr)
    node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLModelNode", name)
    node.SetAndObservePolyData(pd); node.HideFromEditorsOn()
    node.SetAttribute("PlaceLandmarkGrid.fullLength", str(m["diag"]))
    node.SetAttribute("PlaceLandmarkGrid.info", "faces kept %d of %d nearby" % (len(keep), len(idx)))
    return node

def _geodesic(m, a, b):
    dj = vtk.vtkDijkstraGraphGeodesicPath(); dj.SetInputData(m["pd"])
    dj.SetStartVertex(m["ploc"].FindClosestPoint(list(a))); dj.SetEndVertex(m["ploc"].FindClosestPoint(list(b))); dj.Update()
    p = numpy_support.vtk_to_numpy(dj.GetOutput().GetPoints().GetData())
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum()) if len(p) > 1 else 0.0

def patchQuality(patch):
    """Placement quality of one patch, measured against the full model. Returns (metrics, reasons)."""
    m = meshArrays(patch.fullModel)
    r = int(patch.resolution)
    G = slicer.util.arrayFromMarkupsControlPoints(patch.gridNode).reshape(r, r, 3).astype(float)
    flat = G.reshape(-1, 3)
    q = {}; reasons = []
    # cells
    cn = np.cross(G[1:, :-1] - G[:-1, :-1], G[:-1, 1:] - G[:-1, :-1])
    area = np.linalg.norm(cn, axis=2); cn = cn / np.maximum(area, 1e-12)[:, :, None]
    adj = np.concatenate([(cn[:, 1:] * cn[:, :-1]).sum(axis=2).ravel(), (cn[1:] * cn[:-1]).sum(axis=2).ravel()])
    q["minNeighborCellAgreement"] = float(adj.min())
    q["cellAreaRatio"] = float(area.max() / max(area.min(), 1e-12))
    # which way does the surface face under every grid point
    vn = np.zeros((r, r, 3))
    for dj, di in ((0, 0), (1, 0), (0, 1), (1, 1)): vn[dj:dj + r - 1, di:di + r - 1] += cn
    vn = vn.reshape(-1, 3); vn /= np.maximum(np.linalg.norm(vn, axis=1), 1e-12)[:, None]
    cp = [0.0] * 3; cid = vtk.reference(0); sub = vtk.reference(0); d2 = vtk.reference(0.0)
    faceN = []; dist = []
    for p in flat:
        m["loc"].FindClosestPoint(p.tolist(), cp, cid, sub, d2); faceN.append(m["N"][int(cid)]); dist.append(float(d2) ** 0.5)
    faceN = np.array(faceN); dist = np.array(dist)
    dots = (faceN * vn).sum(axis=1)
    if np.median(dots) < 0: dots = -dots
    cornerIdx = [0, r - 1, r * r - 1, r * r - r]
    isCorner = np.zeros(r * r, bool); isCorner[cornerIdx] = True
    q["pointsFacingAway"] = int((dots[~isCorner] < 0).sum())
    q["cornersFacingAway"] = int((dots[isCorner] < 0).sum())
    q["minFacing"] = float(dots.min())
    q["maxOffSurface"] = float(dist[~isCorner].max()); q["maxCornerOffSurface"] = float(dist[isCorner].max())
    # edges
    edges = [G[0], G[:, -1], G[-1][::-1], G[:, 0][::-1]]
    stepRatio = []; wander = []
    curves = [patch.gridLine0, patch.gridLine1, patch.gridLine2, patch.gridLine3]
    for e, curve in zip(edges, curves):
        st = np.linalg.norm(np.diff(e, axis=0), axis=1); stepRatio.append(float(st.max() / max(st.min(), 1e-12)))
        geo = _geodesic(m, e[0], e[-1]); wander.append(float(curve.GetCurveLengthWorld() / geo) if geo > 0 else 0.0)
    q["maxEdgeStepRatio"] = max(stepRatio); q["maxEdgeWander"] = max(wander)
    # interior points that jumped away from their neighbours
    if r > 2:
        nb = (G[:-2, 1:-1] + G[2:, 1:-1] + G[1:-1, :-2] + G[1:-1, 2:]) / 4
        sp = (np.linalg.norm(G[:-2, 1:-1] - G[2:, 1:-1], axis=2) + np.linalg.norm(G[1:-1, :-2] - G[1:-1, 2:], axis=2)) / 4
        q["maxJump"] = float((np.linalg.norm(G[1:-1, 1:-1] - nb, axis=2) / np.maximum(sp, 1e-12)).max())
    # angle of the outline at each corner, measured on the patch (180 = straight, more = bent inward)
    meanN = cn.reshape(-1, 3).mean(axis=0); meanN /= max(np.linalg.norm(meanN), 1e-12)
    angles = []
    for (j, i), (dj1, di1), (dj2, di2) in (((0, 0), (0, 1), (1, 0)), ((0, r - 1), (1, 0), (0, -1)), ((r - 1, r - 1), (0, -1), (-1, 0)), ((r - 1, 0), (-1, 0), (0, 1))):
        u = G[j + dj1, i + di1] - G[j, i]; v = G[j + dj2, i + di2] - G[j, i]
        localN = cn[min(j, r - 2), min(i, r - 2)]
        ang = np.degrees(np.arctan2(np.linalg.norm(np.cross(u, v)), np.dot(u, v)))
        if np.dot(np.cross(v, u), meanN) * np.sign(np.dot(cn.reshape(-1, 3) @ meanN, np.ones((r - 1) ** 2))) < 0: ang = 360 - ang
        angles.append(float(ang))
    q["maxCornerAngle"] = max(angles)
    if q["maxCornerAngle"] > 170: reasons.append("outline is straight or bent inward at a corner (%.0f degrees): the four landmarks do not make a proper four-sided patch here" % q["maxCornerAngle"])
    elif q["minNeighborCellAgreement"] < 0.0: reasons.append("grid folds over itself")
    if q["cellAreaRatio"] > 8: reasons.append("grid cells very uneven in size (x%.0f)" % q["cellAreaRatio"])
    if q["pointsFacingAway"] > 0: reasons.append("%d grid point(s) on a surface facing away from the patch" % q["pointsFacingAway"])
    if q["cornersFacingAway"] > 0: reasons.append("%d corner landmark(s) on a surface facing away from the patch" % q["cornersFacingAway"])
    if q["maxEdgeStepRatio"] > 1.5: reasons.append("uneven spacing along an edge (x%.1f)" % q["maxEdgeStepRatio"])
    if q["maxEdgeWander"] > 1.3: reasons.append("an edge curve wanders (x%.1f the direct surface path)" % q["maxEdgeWander"])
    if q.get("maxJump", 0) > 0.75: reasons.append("an interior point sits far from its neighbours")
    return q, reasons


class PlaceLandmarkGridLogic(ScriptedLoadableModuleLogic):
    """This class should implement all the actual
    computation done by your module.  The interface
    should be such that other python code can import
    this class and make use of the functionality without
    requiring an instance of the Widget.
    Uses ScriptedLoadableModuleLogic base class, available at:
    https://github.com/Slicer/Slicer/blob/main/Base/Python/slicer/ScriptedLoadableModule.py
    """

    def __init__(self):
        """
        Called when the logic class is instantiated. Can be used for initializing member variables.
        """
        ScriptedLoadableModuleLogic.__init__(self)

    def closestSurfacePoints(self, modelNode, points):
        """
        Closest points on the model surface. The cell locator is kept until the model changes.
        """
        polyData = modelNode.GetPolyData()
        cacheKey = (modelNode.GetID(), polyData.GetMTime())
        if getattr(PlaceLandmarkGridLogic, "_surfaceLocatorKey", None) != cacheKey:
          locator = vtk.vtkStaticCellLocator()
          locator.SetDataSet(polyData)
          locator.BuildLocator()
          PlaceLandmarkGridLogic._surfaceLocator = locator
          PlaceLandmarkGridLogic._surfaceLocatorKey = cacheKey
        locator = PlaceLandmarkGridLogic._surfaceLocator
        closestPoint = [0.0, 0.0, 0.0]
        cellId = vtk.reference(0)
        subId = vtk.reference(0)
        distance2 = vtk.reference(0.0)
        projected = []
        for point in points:
          locator.FindClosestPoint([float(point[0]), float(point[1]), float(point[2])], closestPoint, cellId, subId, distance2)
          projected.append(list(closestPoint))
        return np.array(projected)

    def resamplePolyline(self, polyline, count):
        """
        count points at equal steps of length along a polyline, including both of its ends.
        """
        arcLength = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(polyline, axis=0), axis=1))])
        positions = arcLength[-1] * np.arange(count) / (count - 1)
        return np.column_stack([np.interp(positions, arcLength, polyline[:, dim]) for dim in range(3)])

    def edgePoints(self, curveNode, count, startPoint, endPoint, modelNode):
        """
        Points at equal steps along an edge of a patch, from startPoint to endPoint (the two corners).
        The edge follows the surface-constrained edge curve through the edge midpoint.
        Each half (corner to midpoint) is sampled separately, so the midpoint stays the middle grid point.
        The points depend only on the two corners, the midpoint and the surface, so two patches that share
        an edge get the same points on it, whatever the shape of the rest of each patch.
        The corners are returned exactly as given: resampling a surface-constrained curve can move its own
        end points, so the ends of the curve are not trusted, and curve points that do not advance from one
        end of a half towards the other are dropped. The points between the corners are put on the model surface.
        """
        curvePoints = curveNode.GetCurvePointsWorld()
        points = np.array([curvePoints.GetPoint(i) for i in range(curvePoints.GetNumberOfPoints())])
        midIndex = curveNode.GetCurvePointIndexFromControlPointIndex(1)
        startPoint = np.array(startPoint, dtype=float)
        endPoint = np.array(endPoint, dtype=float)
        midPoint = points[midIndex].copy()
        # Always work from the same end of the edge, so the result does not depend on the direction it was drawn in
        reverse = tuple(startPoint) > tuple(endPoint)
        if reverse:
          points = points[::-1]
          midIndex = len(points) - 1 - midIndex
          startPoint, endPoint = endPoint, startPoint
        pieces = []
        for segment, fromPoint, toPoint in ((points[1:midIndex], startPoint, midPoint), (points[midIndex + 1:-1], midPoint, endPoint)):
          chord = toPoint - fromPoint
          chordLength2 = float(np.dot(chord, chord))
          kept = [fromPoint]
          lastPosition = 0.0
          # if the midpoint sits on a corner the half has no length and is left as that single step
          for point in (segment if chordLength2 > 0.0 else []):
            position = float(np.dot(point - fromPoint, chord)) / chordLength2
            offset = np.linalg.norm((point - fromPoint) - position * chord)
            if lastPosition < position < 1.0 and offset < 0.25 * math.sqrt(chordLength2):
              kept.append(point)
              lastPosition = position
          kept.append(toPoint)
          pieces.append(np.array(kept))
        if count % 2 == 1:
          # odd resolution: the midpoint is the middle grid point, each half gets the same number of steps
          half = (count - 1) // 2
          samples = np.concatenate([self.resamplePolyline(pieces[0], half + 1)[:-1], self.resamplePolyline(pieces[1], half + 1)])
        else:
          # even resolution: no grid point falls on the midpoint, so the whole edge is sampled at equal steps
          samples = self.resamplePolyline(np.concatenate([pieces[0], pieces[1][1:]]), count)
        samples[1:-1] = self.closestSurfacePoints(modelNode, samples[1:-1])
        if reverse:
          samples = samples[::-1]
        return samples

    def placeGrid(self, gridResolution, patch):
        """
        Warp the flat grid onto the patch. Every point on the boundary of the grid is tied to a point at an
        equal step along the corresponding edge curve; the interior follows from the thin-plate spline through them.
        """
        gridNode = patch.gridNode
        for cornerNode in (patch.cornerPoint0, patch.cornerPoint1, patch.cornerPoint2):
          gridNode.AddControlPoint(cornerNode.GetNthControlPointPosition(0))
        gridPointNumber = gridResolution*gridResolution
        # grid index of corner 0..3, and the index step along the edge that starts at that corner.
        # The corners go around the patch (0 -> 1 -> 2 -> 3 -> 0) while the grid is stored row by row, so corner 2
        # is the last grid point and corner 3 the first point of the last row.
        edgeStarts = [0, gridResolution-1, gridPointNumber-1, gridPointNumber-gridResolution]
        edgeSteps = [1, gridResolution, -1, -gridResolution]
        edgeCurves = [patch.gridLine0, patch.gridLine1, patch.gridLine2, patch.gridLine3]
        corners = [cornerNode.GetNthControlPointPosition(0) for cornerNode in (patch.cornerPoint0, patch.cornerPoint1, patch.cornerPoint2, patch.cornerPoint3)]
        sourcePoints = vtk.vtkPoints()
        targetPoints = vtk.vtkPoints()
        patch.boundaryIndexes = []
        patch.boundaryPoints = []
        for edge in range(4):
          samples = self.edgePoints(edgeCurves[edge], gridResolution, corners[edge], corners[(edge+1) % 4], patch.edgeConstraintNodes[edge])
          # the last point of an edge is the first point of the next one
          for k in range(gridResolution-1):
            gridIndex = edgeStarts[edge] + k*edgeSteps[edge]
            sourcePoints.InsertNextPoint(gridNode.GetNthControlPointPosition(gridIndex))
            targetPoints.InsertNextPoint(samples[k])
            patch.boundaryIndexes.append(gridIndex)
            patch.boundaryPoints.append(samples[k])

        transform = vtk.vtkThinPlateSplineTransform()
        transform.SetSourceLandmarks( sourcePoints )
        transform.SetTargetLandmarks( targetPoints )
        transform.SetBasisToR()  # for 3D transform

        transformNode=slicer.mrmlScene.AddNewNodeByClass("vtkMRMLTransformNode","TPS")
        transformNode.SetAndObserveTransformToParent(transform)
        gridNode.SetAndObserveTransformNodeID(transformNode.GetID())
        gridNode.HardenTransform()
        slicer.mrmlScene.RemoveNode(transformNode)

    def pinBoundary(self, patch):
        """
        Put the boundary points of the grid back on their edge curves. Relaxation and projection are meant
        for the interior; the boundary is already on the surface and must stay identical between patches.
        """
        wasModifying = patch.gridNode.StartModify()
        for gridIndex, point in zip(patch.boundaryIndexes, patch.boundaryPoints):
          patch.gridNode.SetNthControlPointPosition(gridIndex, point)
        patch.gridNode.EndModify(wasModifying)

    def flipSurfacePatchOrientation(self, gridModelNode):
      reverse = vtk.vtkReverseSense()
      reverse.SetInputData(gridModelNode.GetPolyData())
      reverse.Update()
      gridModelNode.SetAndObservePolyData(reverse.GetOutput())
      normals = vtk.vtkPolyDataNormals()
      normals.SetInputData(gridModelNode.GetPolyData())
      normals.Update()
      gridModelNode.SetAndObservePolyData(normals.GetOutput())

    def projectPatch(self, model, markupNode, markupModel, projectionFactor, flipNormalsFlag):
      points = self.markup2VtkPoints(markupNode)
      if markupModel is None or markupModel.GetPolyData() is None or markupModel.GetPolyData().GetNumberOfPoints() == 0:
        logging.warning("PlaceLandmarkGrid: the surface of %s is not available yet; projection skipped" % markupNode.GetName())
        return
      fullLength = model.GetAttribute("PlaceLandmarkGrid.fullLength")
      maxProjection = (float(fullLength) if fullLength else model.GetPolyData().GetLength()) * projectionFactor
      if flipNormalsFlag:
        gridModelFlip=slicer.mrmlScene.AddNewNodeByClass("vtkMRMLModelNode","gridModelTemp")
        gridModelFlip.SetAndObservePolyData(markupModel.GetPolyData())
        self.flipSurfacePatchOrientation(gridModelFlip)
        projectedPoints = self.projectPointsPolydata(gridModelFlip.GetPolyData(), model.GetPolyData(), points, maxProjection)
        slicer.mrmlScene.RemoveNode(gridModelFlip)
      else:
        projectedPoints = self.projectPointsPolydata(markupModel.GetPolyData(), model.GetPolyData(), points, maxProjection)
      self.updateGridPoints(markupNode, projectedPoints)

    def updateGridPoints(self, grid, pointsVtk):
      wasModifying = grid.StartModify()
      for i in range(pointsVtk.GetNumberOfPoints()):
        p = pointsVtk.GetPoint(i)
        grid.SetNthControlPointPosition(i,p)
      grid.EndModify(wasModifying)

    def markup2VtkPoints(self, markupNode):
      # Convert markup points to VTK points
      pointsVtk = vtk.vtkPoints()
      for i in range(markupNode.GetNumberOfControlPoints()):
        p=markupNode.GetNthControlPointPosition(i)
        pointsVtk.InsertNextPoint(p)
      return pointsVtk

    def vtkPoints2Markup(self, pointsVtk):
      # Convert markup points to VTK points
      markupNode= slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode',"projected landmarks")
      markupNode.CreateDefaultDisplayNodes()
      for i in range(pointsVtk.GetNumberOfPoints()):
        p = pointsVtk.GetPoint(i)
        markupNode.AddControlPoint(p)
      markupNode.GetDisplayNode().SetTextScale(0)
      return markupNode

    def projectPointsPolydata(self, sourcePolydata, targetPolydata, originalPoints, rayLength):
      #set up polydata for projected points to return
      projectedPointData = vtk.vtkPolyData()
      projectedPoints = vtk.vtkPoints()
      projectedPointData.SetPoints(projectedPoints)

      #set up locater for intersection with normal vector rays
      obbTree = vtk.vtkOBBTree()
      obbTree.SetDataSet(targetPolydata)
      obbTree.BuildLocator()

      #set up point locator for finding surface normals and closest point
      pointLocator = vtk.vtkPointLocator()
      pointLocator.SetDataSet(sourcePolydata)
      pointLocator.BuildLocator()

      targetPointLocator = vtk.vtkPointLocator()
      targetPointLocator.SetDataSet(targetPolydata)
      targetPointLocator.BuildLocator()

      #get surface normal from each landmark point
      rayDirection=[0,0,0]
      normalArray = sourcePolydata.GetPointData().GetArray("Normals")
      if(not normalArray):
        print("no normal array, calculating....")
        normalFilter=vtk.vtkPolyDataNormals()
        normalFilter.ComputePointNormalsOn()
        normalFilter.SetInputData(sourcePolydata)
        normalFilter.Update()
        normalArray = normalFilter.GetOutput().GetPointData().GetArray("Normals")
        if(not normalArray):
          print("Error: no normal array")
          return projectedPointData
      for index in range(originalPoints.GetNumberOfPoints()):
        originalPoint= originalPoints.GetPoint(index)
        # get ray direction from closest normal
        closestPointId = pointLocator.FindClosestPoint(originalPoint)
        rayDirection = normalArray.GetTuple(closestPointId)
        rayEndPoint=[0,0,0]
        for dim in range(len(rayEndPoint)):
          rayEndPoint[dim] = originalPoint[dim] + rayDirection[dim]* rayLength
        intersectionIds=vtk.vtkIdList()
        intersectionPoints=vtk.vtkPoints()
        obbTree.IntersectWithLine(originalPoint,rayEndPoint,intersectionPoints,intersectionIds)
        #if there are intersections, update the point to most external one.
        if intersectionPoints.GetNumberOfPoints() > 0:
          exteriorPoint = intersectionPoints.GetPoint(intersectionPoints.GetNumberOfPoints()-1)
          projectedPoints.InsertNextPoint(exteriorPoint)
        #if there are no intersections, reverse the normal vector
        else:
          for dim in range(len(rayEndPoint)):
            rayEndPoint[dim] = originalPoint[dim] + rayDirection[dim]* -rayLength
          obbTree.IntersectWithLine(originalPoint,rayEndPoint,intersectionPoints,intersectionIds)
          if intersectionPoints.GetNumberOfPoints()>0:
            exteriorPoint = intersectionPoints.GetPoint(0)
            projectedPoints.InsertNextPoint(exteriorPoint)
          #if none in reverse direction, use closest mesh point
          else:
            closestPointId = targetPointLocator.FindClosestPoint(originalPoint)
            rayOrigin = targetPolydata.GetPoint(closestPointId)
            projectedPoints.InsertNextPoint(rayOrigin)
      return projectedPointData

    def relaxGrid(self, gridNode, modelNode, gridResolution, relaxation, iterations):
      if modelNode is None or modelNode.GetPolyData() is None or modelNode.GetPolyData().GetNumberOfCells() == 0:
        logging.warning("PlaceLandmarkGrid: no surface to relax the grid on; relaxation skipped")
        return
      gridResolutionU = gridResolution
      gridResolutionV = gridResolution
      gridPointsPolyData = vtk.vtkPolyData()
      gridPoints = vtk.vtkPoints()
      gridPoints.SetNumberOfPoints(gridResolutionU * gridResolutionV)
      for pointIndex in range(gridResolutionV * gridResolutionU):
        gridPoints.SetPoint(pointIndex, gridNode.GetNthControlPointPosition(pointIndex))
      gridPointsPolyData.SetPoints(gridPoints)

      # Create poly data from array for smoothing
      polygons = vtk.vtkCellArray()
      for y in range(gridResolutionV-1):
        for x in range(gridResolutionU-1):
          polygon = vtk.vtkPolygon()
          polygonPointIds = polygon.GetPointIds()
          polygonPointIds.SetNumberOfIds(4)
          polygonPointIds.SetId(0, y * gridResolutionU + x)
          polygonPointIds.SetId(1, y * gridResolutionU + x + 1)
          polygonPointIds.SetId(2, (y + 1) * gridResolutionU + x + 1)
          polygonPointIds.SetId(3, (y + 1) * gridResolutionU + x)
          polygons.InsertNextCell(polygon)
      gridPointsPolyData.SetPolys(polygons)

      # Perform poly data smoothing
      smoothPolyDataFilter = vtk.vtkSmoothPolyDataFilter()
      smoothPolyDataFilter.SetInputDataObject(gridPointsPolyData)
      smoothPolyDataFilter.SetSourceData(modelNode.GetPolyData())
      smoothPolyDataFilter.SetBoundarySmoothing(0)
      smoothPolyDataFilter.SetRelaxationFactor(relaxation)
      smoothPolyDataFilter.SetNumberOfIterations(iterations)
      smoothPolyDataFilter.Update()

      pdNew=smoothPolyDataFilter.GetOutput()
      pdNewPoints = pdNew.GetPoints()
      wasModifying = gridNode.StartModify()  # one update of the grid for all points, not one per point
      for i in range(pdNewPoints.GetNumberOfPoints()):
        p = pdNewPoints.GetPoint(i)
        gridNode.SetNthControlPointPosition(i,p)
      gridNode.EndModify(wasModifying)

    def mergeGrids(self, gridTreeView, markupsTreeView, tolerance, patchList=None):
      mergedNodeName = "mergedGridMarkupsNode"
      mergedNode = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLMarkupsFiducialNode', mergedNodeName)
      purple=[1,0,1]
      mergedNode.GetDisplayNode().SetSelectedColor(purple)
      mergedNode.GetDisplayNode().SetTextScale(0)
      # get node lists
      gridNodeIDs=gridTreeView.selectedIndexes()
      gridNodeList = vtk.vtkCollection()
      for id in gridNodeIDs:
        if id.column() == 0:
          currentNode = slicer.util.getNode(id.data())
          gridNodeList.AddItem(currentNode)
      markupNodeIDs=markupsTreeView.selectedIndexes()
      markupNodeList = vtk.vtkCollection()
      for id in markupNodeIDs:
        if id.column() == 0:
          currentNode = slicer.util.getNode(id.data())
          markupNodeList.AddItem(currentNode)
      # Patches whose corners sit on landmarks are merged by identity: a point on a shared edge is the same point
      # in both patches by construction, so no distance tolerance is involved. Anything else uses the distance merge.
      patches = self.linkedPatchesForMerge(gridNodeList, markupNodeList, patchList)
      if patches:
        try:
          self.mergeLinkedPatches(patches, markupNodeList.GetItemAsObject(0), mergedNode)
        except ValueError as e:
          slicer.mrmlScene.RemoveNode(mergedNode)
          slicer.util.errorDisplay("Grids were not merged: %s" % e)
          return False
      else:
        self.mergePointsAndGrids(gridNodeList, markupNodeList, mergedNode, tolerance)
      mergedNode.SetLocked(True)
      return True

    def linkedPatchesForMerge(self, gridNodeList, markupNodeList, patchList):
      """
      The patches of the selected grids, in selection order, if every selected grid belongs to a patch whose corners
      are tied to landmarks of the one selected point list. Otherwise None.
      """
      if not patchList or markupNodeList.GetNumberOfItems() != 1 or gridNodeList.GetNumberOfItems() == 0:
        return None
      landmarkNode = markupNodeList.GetItemAsObject(0)
      patchByGridID = {patch.gridNode.GetID(): patch for patch in patchList if getattr(patch, "hasGrid", False)}
      patches = []
      for gridNode in gridNodeList:
        patch = patchByGridID.get(gridNode.GetID())
        if patch is None or getattr(patch, "landmarkNode", None) is None or patch.landmarkNode.GetID() != landmarkNode.GetID():
          return None
        if not patch.updateLandmarkIndexes():
          return None
        patches.append(patch)
      return patches

    def patchPointKeys(self, landmarkIndexes, resolution, patchIndex):
      """
      Identity of every point of a patch: a corner is its landmark, a point on an edge is (the two landmarks of the
      edge, step along the edge counted from the lower-numbered landmark), an interior point belongs to its patch.
      """
      pointNumber = resolution * resolution
      keys = [("P", patchIndex, i) for i in range(pointNumber)]
      edgeStarts = [0, resolution-1, pointNumber-1, pointNumber-resolution]
      edgeSteps = [1, resolution, -1, -resolution]
      for edge in range(4):
        a, b = landmarkIndexes[edge], landmarkIndexes[(edge+1) % 4]
        keys[edgeStarts[edge]] = ("LM", a)
        for k in range(1, resolution-1):
          keys[edgeStarts[edge] + k*edgeSteps[edge]] = ("E", min(a, b), max(a, b), k if a < b else resolution-1-k)
      return keys

    def mergeLinkedPatches(self, patches, landmarkNode, mergedNode):
      """
      Merge patches by identity. Each point on a shared edge is kept once, each corner is replaced by its landmark.
      The order is the same as in the distance merge: semi-landmarks (patch by patch), then all landmarks of the list.
      Raises ValueError if two patches sharing an edge have different resolutions.
      """
      edgeResolution = {}
      for patch in patches:
        resolution = int(patch.resolution)
        for cornerNode, index in zip((patch.cornerPoint0, patch.cornerPoint1, patch.cornerPoint2, patch.cornerPoint3), patch.landmarkIndexes):
          if np.linalg.norm(np.array(cornerNode.GetNthControlPointPosition(0)) - np.array(landmarkNode.GetNthControlPointPosition(index))) > 1e-3:
            raise ValueError("a corner of %s is not on landmark %d any more. Move that landmark slightly to rebuild the patch, then merge again." % (patch.name, index+1))
        if len(set(patch.landmarkIndexes)) != 4:
          raise ValueError("%s does not have four different corner landmarks." % patch.name)
        for edge in range(4):
          a, b = patch.landmarkIndexes[edge], patch.landmarkIndexes[(edge+1) % 4]
          edgeKey = (min(a, b), max(a, b))
          if edgeResolution.setdefault(edgeKey, resolution) != resolution:
            raise ValueError("the edge between landmarks %d and %d is shared by patches of resolution %d and %d. Patches that share an edge must have the same resolution."
                             % (edgeKey[0]+1, edgeKey[1]+1, edgeResolution[edgeKey], resolution))
      seen = set()
      semiPoints = []
      largestMismatch = 0.0
      firstPosition = {}
      for patchIndex, patch in enumerate(patches):
        resolution = int(patch.resolution)
        keys = self.patchPointKeys(patch.landmarkIndexes, resolution, patchIndex)
        for i, key in enumerate(keys):
          if key[0] == "LM":
            continue
          position = np.array(patch.gridNode.GetNthControlPointPosition(i))
          if key in seen:
            largestMismatch = max(largestMismatch, float(np.linalg.norm(position - firstPosition[key])))
            continue
          seen.add(key)
          firstPosition[key] = position
          semiPoints.append(position)
      wasModifying = mergedNode.StartModify()
      for position in semiPoints:
        index = mergedNode.AddControlPoint(position)
        mergedNode.SetNthControlPointDescription(index, "Semi")
      for i in range(landmarkNode.GetNumberOfControlPoints()):
        index = mergedNode.AddControlPoint(landmarkNode.GetNthControlPointPosition(i))
        mergedNode.SetNthControlPointDescription(index, "Fixed")
      mergedNode.EndModify(wasModifying)
      if largestMismatch > 1e-3:
        logging.warning("PlaceLandmarkGrid: copies of a shared edge point were up to %.3f mm apart; the first one was kept." % largestMismatch)
      print("Total Landmarks: ", mergedNode.GetNumberOfControlPoints())
      print("Fixed Landmarks: ", landmarkNode.GetNumberOfControlPoints())
      print("Semi-Landmarks: ", len(semiPoints))

    def getGridMinResolutionSize(self, grid):
       # Smallest spacing (in world units) between adjacent grid points,
       # measured along the two grid directions.
       p1 = grid.GetNthControlPointPosition(0)
       p2 = grid.GetNthControlPointPosition(1)
       p3 = grid.GetNthControlPointPosition(grid.GetGridResolution()[0])
       length = math.sqrt(vtk.vtkMath().Distance2BetweenPoints(p1, p2))
       width = math.sqrt(vtk.vtkMath().Distance2BetweenPoints(p1, p3))
       return(min(length, width))

    def mergePointsAndGrids(self, gridList, markupList, mergedNode, tolerance):
      mergedPoints = vtk.vtkPoints()
      resolutions = []
      # add grid points - semi-landmarks
      for currentNode in gridList:
        resolution = self.getGridMinResolutionSize(currentNode)
        resolutions.append(resolution)
        if mergedNode.GetNumberOfControlPoints() == 0:
          for i in range(currentNode.GetNumberOfControlPoints()):
            mergedNode.AddControlPoint(currentNode.GetNthControlPointPosition(i))
            currentPointIndex = mergedNode.GetNumberOfControlPoints()-1
            mergedNode.SetNthControlPointDescription(currentPointIndex,"Semi")
          continue
        for i in range(currentNode.GetNumberOfControlPoints()):
          currentPoint = currentNode.GetNthControlPointPosition(i)
          closestPointIndex = mergedNode.GetClosestControlPointIndexToPositionWorld(currentPoint)
          if closestPointIndex>=0:
            closestPoint = mergedNode.GetNthControlPointPosition(closestPointIndex)
            distance = math.sqrt(vtk.vtkMath().Distance2BetweenPoints(currentPoint, closestPoint))
            if distance > resolution * tolerance:
              mergedNode.AddControlPoint(currentPoint)
              currentPointIndex = mergedNode.GetNumberOfControlPoints()-1
              mergedNode.SetNthControlPointDescription(currentPointIndex,"Semi")
      overallSpatialConstraint = min(resolutions) * tolerance
      # add markup points - fixed landmarks
      for currentNode in markupList:
        for i in range(currentNode.GetNumberOfControlPoints()):
          currentPoint = currentNode.GetNthControlPointPosition(i)
          closestPointIndex = mergedNode.GetClosestControlPointIndexToPositionWorld(currentPoint)
          if closestPointIndex>=0:
            closestPoint = mergedNode.GetNthControlPointPosition(closestPointIndex)
            distance = math.sqrt(vtk.vtkMath().Distance2BetweenPoints(currentPoint, closestPoint))
            if distance < overallSpatialConstraint:
              if mergedNode.GetNthControlPointDescription(closestPointIndex) != "Fixed":
                mergedNode.RemoveNthControlPoint(closestPointIndex)
          mergedNode.AddControlPoint(currentPoint)
          currentPointIndex = mergedNode.GetNumberOfControlPoints()-1
          mergedNode.SetNthControlPointDescription(currentPointIndex,"Fixed")
      #check point numbers
      fixedPointCount = 0
      semiLMPointCount = 0
      for i in range(mergedNode.GetNumberOfControlPoints()):
        if mergedNode.GetNthControlPointDescription(i) == "Fixed":
          fixedPointCount+=1
        elif mergedNode.GetNthControlPointDescription(i) == "Semi":
          semiLMPointCount+=1
      print("Total Landmarks: ", mergedNode.GetNumberOfControlPoints())
      print("Fixed Landmarks: ", fixedPointCount)
      print("Semi-Landmarks: ", semiLMPointCount)

    def addLandmarksFromTemplateToGrid(self, associatedLandmarks, fiducialNode):
        """
        Creates a new grid patch based on the loaded template JSON file. The corner points of the grid are set to the positions of the landmarks specified in the template.
        Adds the grid to the selected fiducial node.
        """
        # Set the corner points in the grid outline
        try:
          setPointCount = self.activeOutline.GetNumberOfDefinedControlPoints()
          if setPointCount < 4:
            for idx in associatedLandmarks:
              fiducialPosition = np.zeros(3)
              fiducialNode.GetNthControlPointPosition(idx, fiducialPosition)
              self.activeOutline.SetNthControlPointPosition(setPointCount, fiducialPosition)
              setPointCount += 1
          else:
            qt.QMessageBox.critical(slicer.util.mainWindow(),
            'Active grid is not empty', f'The active grid already has {setPointCount} defined points. Please clear the grid before adding points from the template.')
        except Exception as e:
          qt.QMessageBox.critical(slicer.util.mainWindow(), 'Unexpected error', f'Error setting control points: {str(e)}')
