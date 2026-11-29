import json
import logging
import os
import qt
import vtk
import ctk
import slicer
from slicer.ScriptedLoadableModule import *
from slicer.util import VTKObservationMixin

import math
import numpy as np
import scipy.linalg as sp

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
        tabsWidget.addTab(mergeTab, "Merge Grids")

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

        # Create logic class. Logic implements all computations that should be possible to run
        # in batch mode, without a graphical user interface.
        self.logic = PlaceLandmarkGridLogic()
        self.logic.activeOutline = None

        # Connections
        self.modelSelector.connect('currentNodeChanged(vtkMRMLNode*)', self.onSelect)
        self.gridSelector.connect('currentIndexChanged(int)', self.onSelectGrid)
        self.flipNormalsCheckBox.connect('stateChanged(int)', self.onResampleGrid)
        self.createGridButton.connect('clicked(bool)', self.onCreateGridButton)
        self.createGridFromPointsButton.connect('clicked(bool)', self.onCreateGridFromPointsButton)
        self.fiducialSelector.currentNodeChanged.connect(self.onFiducialNodeSelectionChanged)
        self.createTemplateButton.clicked.connect(self.onCreateTemplateButtonClicked)
        self.loadTemplateButton.clicked.connect(self.onLoadTemplateButtonClicked)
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

      observerTagGridMid0 = self.patch.midPoint0.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)
      observerTagGridMid1 = self.patch.midPoint1.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)
      observerTagGridMid2 = self.patch.midPoint2.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)
      observerTagGridMid3 = self.patch.midPoint3.AddObserver(slicer.vtkMRMLMarkupsCurveNode.PointEndInteractionEvent, self.refreshGrid)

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
      self.onSampleGrid()

    def updateCurrentPatch(self, newPatch):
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
          self.patchList.pop(index-1)

    def onMergeGridButton(self):
      logic =  PlaceLandmarkGridLogic()
      toleranceValue = self.mergeToleranceSlider.value
      logic.mergeGrids(self.gridView, self.markupsGridView, toleranceValue)

    def updateMergeGridButton(self):
      gridNodes=self.gridView.selectedIndexes()
      markupsGridNodes = self.markupsGridView.selectedIndexes()
      self.mergeGridButton.enabled = bool(gridNodes or markupsGridNodes)

#
# InteractivePatch class definition
#
class InteractivePatch:
  def __init__(self, closedCurve, surfaceConstraintNode, gridID):
    self.name = "gridPatch_" + gridID
    self.gridID = gridID
    self.constraintNode = surfaceConstraintNode
    self.hasGrid = False
    self.resolution = 5
    self.colorValue=[0,0,0]
    colorNode=slicer.util.getNode("vtkMRMLColorTableNodeLabels")
    colorNode.GetLookupTable().GetColor(int(gridID)+1,self.colorValue)

    self.cornerPoint0 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint0")
    self.cornerPoint0.AddControlPoint(closedCurve.GetNthControlPointPosition(0))
    self.cornerPoint0.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint0.GetDisplayNode().SetTextScale(0)
    self.tagC0 = self.cornerPoint0.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)
    self.cornerPoint1 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint1")
    self.cornerPoint1.AddControlPoint(closedCurve.GetNthControlPointPosition(1))
    self.cornerPoint1.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint1.GetDisplayNode().SetTextScale(0)
    self.tagC1 = self.cornerPoint1.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)
    self.cornerPoint2 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint2")
    self.cornerPoint2.AddControlPoint(closedCurve.GetNthControlPointPosition(2))
    self.cornerPoint2.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint2.GetDisplayNode().SetTextScale(0)
    self.tagC2 = self.cornerPoint2.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)
    self.cornerPoint3 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsFiducialNode", "cornerPoint3")
    self.cornerPoint3.AddControlPoint(closedCurve.GetNthControlPointPosition(3))
    self.cornerPoint3.GetDisplayNode().SetSelectedColor(0.5,0.3,1)
    self.cornerPoint3.GetDisplayNode().SetTextScale(0)
    self.tagC3 = self.cornerPoint3.AddObserver(slicer.vtkMRMLMarkupsFiducialNode().PointModifiedEvent, self.updateCornerPoint)

    self.gridLine0 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine0")
    self.gridLine0.AddControlPoint(closedCurve.GetNthControlPointPosition(0))
    self.gridLine0.AddControlPoint(closedCurve.GetNthControlPointPosition(1))
    self.gridLine0.SetAndObserveSurfaceConstraintNode(surfaceConstraintNode)
    self.gridLine0.ResampleCurveWorld(self.gridLine0.GetCurveLengthWorld()/2)
    self.gridLine0.SetFixedNumberOfControlPoints(True)
    self.gridLine0.GetDisplayNode().SetGlyphScale(2.5)
    self.gridLine0.GetDisplayNode().SetTextScale(0)
    self.gridLine0.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.gridLine0.LockedOn()

    self.gridLine1 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine1")
    self.gridLine1.AddControlPoint(closedCurve.GetNthControlPointPosition(1))
    self.gridLine1.AddControlPoint(closedCurve.GetNthControlPointPosition(2))
    self.gridLine1.SetAndObserveSurfaceConstraintNode(surfaceConstraintNode)
    self.gridLine1.ResampleCurveWorld(self.gridLine1.GetCurveLengthWorld()/2)
    self.gridLine1.SetFixedNumberOfControlPoints(True)
    self.gridLine1.GetDisplayNode().SetGlyphScale(2.5)
    self.gridLine1.GetDisplayNode().SetTextScale(0)
    self.gridLine1.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.gridLine1.LockedOn()

    self.gridLine2 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine2")
    self.gridLine2.AddControlPoint(closedCurve.GetNthControlPointPosition(2))
    self.gridLine2.AddControlPoint(closedCurve.GetNthControlPointPosition(3))
    self.gridLine2.SetAndObserveSurfaceConstraintNode(surfaceConstraintNode)
    self.gridLine2.ResampleCurveWorld(self.gridLine2.GetCurveLengthWorld()/2)
    self.gridLine2.SetFixedNumberOfControlPoints(True)
    self.gridLine2.GetDisplayNode().SetGlyphScale(2.5)
    self.gridLine2.GetDisplayNode().SetTextScale(0)
    self.gridLine2.GetDisplayNode().SetSelectedColor(self.colorValue)
    self.gridLine2.LockedOn()

    self.gridLine3 = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLMarkupsCurveNode", "gridLine3")
    self.gridLine3.AddControlPoint(closedCurve.GetNthControlPointPosition(3))
    self.gridLine3.AddControlPoint(closedCurve.GetNthControlPointPosition(0))
    self.gridLine3.SetAndObserveSurfaceConstraintNode(surfaceConstraintNode)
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
    #self.gridNode.SetLocked(setLocked)
    self.cornerPoint0.SetLocked(setLocked)
    self.cornerPoint1.SetLocked(setLocked)
    self.cornerPoint2.SetLocked(setLocked)
    self.cornerPoint3.SetLocked(setLocked)
    self.midPoint0.SetLocked(setLocked)
    self.midPoint1.SetLocked(setLocked)
    self.midPoint2.SetLocked(setLocked)
    self.midPoint3.SetLocked(setLocked)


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
          samples = self.edgePoints(edgeCurves[edge], gridResolution, corners[edge], corners[(edge+1) % 4], patch.constraintNode)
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
        for gridIndex, point in zip(patch.boundaryIndexes, patch.boundaryPoints):
          patch.gridNode.SetNthControlPointPosition(gridIndex, point)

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
      maxProjection = (model.GetPolyData().GetLength()) * projectionFactor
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
      for i in range(pointsVtk.GetNumberOfPoints()):
        p = pointsVtk.GetPoint(i)
        grid.SetNthControlPointPosition(i,p)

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
      for i in range(pdNewPoints.GetNumberOfPoints()):
        p = pdNewPoints.GetPoint(i)
        gridNode.SetNthControlPointPosition(i,p)

    def mergeGrids(self, gridTreeView, markupsTreeView, tolerance):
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
      self.mergePointsAndGrids(gridNodeList, markupNodeList, mergedNode, tolerance)
      mergedNode.SetLocked(True)
      return True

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
